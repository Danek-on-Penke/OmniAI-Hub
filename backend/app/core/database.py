"""SQLite WAL initializer, sqlite-vec loader (with fallback), audit hash-chain, and registry seeding."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import socket
import sqlite3
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiosqlite

from app.core.models import (
    AuditLogEntry,
    AuditSeverity,
    CircuitState,
    CliConfig,
    Contour,
    CostTier,
    ModelConfig,
    ProviderConfig,
    ProviderHealth,
    ProviderQuotaConfig,
    ProvidersRegistryConfig,
    ProxyPolicy,
    QuotaMode,
    utc_now_iso,
)
from app.core.security import SecretRedactor

logger = logging.getLogger("omniai.database")

_VEC0_DDL_PATTERN = re.compile(
    r"CREATE\s+VIRTUAL\s+TABLE\s+IF\s+NOT\s+EXISTS\s+obsidian_chunks_vec\s+USING\s+vec0\s*\([^;]*\)\s*;",
    re.IGNORECASE | re.DOTALL,
)

GENESIS_HASH = "GENESIS"


def build_builtin_mock_provider() -> ProviderConfig:
    """Return canonical built-in mock provider for dev/E2E verification without external keys."""
    return ProviderConfig(
        id="mock",
        display_name="Mock Deterministic Provider (Dev/Test)",
        contour=Contour.DIRECT_API,
        enabled=True,
        proxy_policy=ProxyPolicy.DIRECT,
        proxy_profile_id="direct",
        origin_country="US",
        timeout_sec=30.0,
        quota=ProviderQuotaConfig(
            quota_mode=QuotaMode.EXACT_API,
            budget_currency="USD",
            monthly_budget=100.0,
        ),
        models=[
            ModelConfig(
                slug="mock-fast",
                display_name="Mock Fast (Deterministic Streaming)",
                enabled=True,
                cost_tier=CostTier.CHEAP_API,
                modalities=["text", "code", "tool_use"],
                context_window=128000,
                max_output_tokens=8192,
                currency="USD",
                billing_unit="per_1m_tokens",
                input_price=0.10,
                output_price=0.30,
                role_tags=["triage_fast", "general_fast", "mock_default"],
                supported_categories=list(range(1, 26)),
                latency_class="ultra_fast",
            ),
            ModelConfig(
                slug="mock-reasoning",
                display_name="Mock Flagship Reasoning",
                enabled=True,
                cost_tier=CostTier.FLAGSHIP_API,
                modalities=["text", "code", "tool_use", "reasoning"],
                context_window=256000,
                max_output_tokens=16384,
                currency="USD",
                billing_unit="per_1m_tokens",
                input_price=1.00,
                output_price=3.00,
                role_tags=["flagship_reasoning", "code_planner"],
                supported_categories=list(range(1, 26)),
                latency_class="balanced",
            ),
        ],
    )


def build_builtin_mock_cli_provider() -> ProviderConfig:
    """Return built-in offline Contour C mock CLI worker provider for Stage 4 dev/E2E runs."""
    return ProviderConfig(
        id="mock_cli",
        display_name="Mock CLI Worker (Offline Contour C)",
        contour=Contour.CLI_AGENT_BRIDGE,
        enabled=True,
        proxy_policy=ProxyPolicy.DIRECT,
        proxy_profile_id="direct",
        timeout_sec=120.0,
        cli_config=CliConfig(
            binary=sys.executable,
            args_template=[
                "-m",
                "app.orchestrator.mock_cli_worker",
                "--worktree",
                "{worktree_path}",
                "--task-key",
                "{task_key}",
            ],
            supports_worktree_cwd=True,
            utf8_required=True,
        ),
        quota=ProviderQuotaConfig(
            quota_mode=QuotaMode.UNLIMITED_LOCAL,
            budget_currency="NONE",
            monthly_budget=0.0,
        ),
        models=[
            ModelConfig(
                slug="mock-cli-worker",
                display_name="Mock CLI Code Worker",
                enabled=True,
                cost_tier=CostTier.LOCAL_FREE,
                modalities=["text", "code", "tool_use"],
                context_window=128000,
                max_output_tokens=8192,
                currency="NONE",
                billing_unit="subscription_included",
                input_price=0.0,
                output_price=0.0,
                role_tags=["code_worker", "mock_cli"],
                supported_categories=[4, 5, 6, 7, 8, 25],
                latency_class="fast",
            ),
        ],
    )


async def apply_connection_pragmas(conn: aiosqlite.Connection) -> None:
    """Apply canonical SQLite WAL and per-connection safety PRAGMAs."""
    await conn.execute("PRAGMA journal_mode = WAL;")
    await conn.execute("PRAGMA foreign_keys = ON;")
    await conn.execute("PRAGMA synchronous = NORMAL;")
    await conn.execute("PRAGMA temp_store = MEMORY;")
    await conn.execute("PRAGMA busy_timeout = 5000;")


async def try_load_sqlite_vec(conn: aiosqlite.Connection) -> bool:
    """Attempt to load sqlite-vec extension; fall back gracefully with warning if unavailable."""
    try:
        import sqlite_vec

        loadable_path = sqlite_vec.loadable_path()
        await conn.enable_load_extension(True)
        try:
            await conn.load_extension(loadable_path)
        finally:
            await conn.enable_load_extension(False)
        return True
    except Exception as exc:
        logger.warning(
            "sqlite-vec extension unavailable; skipping vec0 table (obsidian_chunks_vec): %s",
            exc,
            extra={"event": "sqlite_vec_unavailable"},
        )
        return False


def compute_audit_entry_hash(
    prev_hash: str,
    created_at: str,
    event_type: str,
    actor: str,
    payload_json: str,
) -> str:
    """Compute canonical SHA-256 hash-chain link matching 06_NETWORK_PROXY_SECURITY.md."""
    raw = f"{prev_hash}|{created_at}|{event_type}|{actor}|{payload_json}".encode()
    return hashlib.sha256(raw).hexdigest()


def _default_provider_limits(provider: ProviderConfig) -> tuple[int, int, int, int, int]:
    """Return sensible default (5h, 7d, 30d, rpm, rpd) limits for seeded providers."""
    if provider.id in {"mock", "mock_cli"} or provider.quota.quota_mode == QuotaMode.UNLIMITED_LOCAL:
        return (0, 0, 0, 0, 0)
    if provider.contour == Contour.CLI_AGENT_BRIDGE:
        return (500_000, 3_500_000, 12_000_000, 20, 300)
    if provider.contour == Contour.WEB_HANDOFF:
        return (150_000, 900_000, 3_000_000, 10, 80)
    if provider.id == "gemini":
        return (400_000, 2_500_000, 10_000_000, 15, 500)
    if provider.id == "openrouter":
        return (500_000, 3_000_000, 10_000_000, 20, 200)
    return (600_000, 4_000_000, 15_000_000, 30, 1000)


class DatabaseManager:
    """Manages SQLite WAL initialization, short-lived connections, audit log, and registry sync."""

    def __init__(self, db_path: Path, schema_sql_path: Path) -> None:
        self.db_path = db_path
        self.schema_sql_path = schema_sql_path
        self.sqlite_vec_available: bool = False

    async def initialize(self, *, force_disable_vec: bool = False) -> bool:
        """Create/migrate database from schemas/database.sql. Returns whether sqlite-vec loaded."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        ddl_sql = self.schema_sql_path.read_text(encoding="utf-8")

        conn = await aiosqlite.connect(str(self.db_path))
        try:
            await apply_connection_pragmas(conn)
            vec_loaded = False if force_disable_vec else await try_load_sqlite_vec(conn)
            self.sqlite_vec_available = vec_loaded

            # Pre-migrate usage_ledger columns if an existing Stage 0-1 DB is upgraded
            # so indexes inside database.sql apply cleanly.
            await self._migrate_usage_ledger_snapshots(conn, backfill=False)
            effective_sql = ddl_sql if vec_loaded else _VEC0_DDL_PATTERN.sub("", ddl_sql)
            await conn.executescript(effective_sql)
            await self._migrate_pipeline_artifacts_html_check(conn)
            await self._migrate_usage_ledger_snapshots(conn, backfill=True)
            await self._migrate_orchestrator_three_tier(conn)
            await self._migrate_stage4b_translation_columns(conn)
            await self._migrate_stage5b_columns_and_tables(conn)
            await self._migrate_stage6a_catalog_and_multikey(conn)
            await self._migrate_stage6b_web_bridge(conn)
            await self._migrate_stage7a_gateway_keys(conn)
            await self._migrate_stage7b_mcp_hub(conn)
            await apply_connection_pragmas(conn)
            await conn.commit()
            return vec_loaded
        finally:
            await conn.close()

    @staticmethod
    async def _migrate_stage7b_mcp_hub(conn: aiosqlite.Connection) -> None:
        """Idempotently migrate mcp_servers (http transport + headers/error) and ensure mcp_tools exists."""
        cur = await conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name = 'mcp_servers';"
        )
        srv_row = await cur.fetchone()
        await cur.close()

        if srv_row is not None:
            table_sql = str(srv_row[1] or "")
            info_cur = await conn.execute("PRAGMA table_info(mcp_servers);")
            existing_cols = {str(col[1]) for col in await info_cur.fetchall()}
            await info_cur.close()

            needs_rebuild = (
                "'http'" not in table_sql
                or "headers_refs_json" not in existing_cols
                or "last_error" not in existing_cols
                or "updated_at" not in existing_cols
            )
            if needs_rebuild:
                saved_tools: list[tuple[Any, ...]] = []
                t_cur = await conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'mcp_tools';"
                )
                has_tools = (await t_cur.fetchone()) is not None
                await t_cur.close()
                if has_tools:
                    rows_cur = await conn.execute(
                        """
                        SELECT id, server_id, tool_name, description, input_schema_json,
                               enabled, require_approval, is_mutating, created_at, updated_at
                        FROM mcp_tools;
                        """
                    )
                    saved_tools = [tuple(r) for r in await rows_cur.fetchall()]
                    await rows_cur.close()
                    await conn.execute("DROP TABLE mcp_tools;")

                await conn.execute(
                    """
                    CREATE TABLE mcp_servers__stage7b_new (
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
                    """
                )
                headers_expr = "headers_refs_json" if "headers_refs_json" in existing_cols else "'{}'"
                error_expr = "last_error" if "last_error" in existing_cols else "NULL"
                updated_expr = "updated_at" if "updated_at" in existing_cols else "created_at"
                await conn.execute(
                    f"""
                    INSERT INTO mcp_servers__stage7b_new (
                        id, name, direction, transport, command_or_url,
                        args_json, env_refs_json, headers_refs_json,
                        mutating_tools_json, enabled, health_status,
                        last_connected_at, last_error, created_at, updated_at
                    )
                    SELECT
                        id, name, direction, transport, command_or_url,
                        args_json, env_refs_json, {headers_expr},
                        mutating_tools_json, enabled, health_status,
                        last_connected_at, {error_expr}, created_at, {updated_expr}
                    FROM mcp_servers;
                    """
                )
                await conn.execute("DROP TABLE mcp_servers;")
                await conn.execute("ALTER TABLE mcp_servers__stage7b_new RENAME TO mcp_servers;")

                await conn.execute(
                    """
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
                    """
                )
                if saved_tools:
                    await conn.executemany(
                        """
                        INSERT INTO mcp_tools (
                            id, server_id, tool_name, description, input_schema_json,
                            enabled, require_approval, is_mutating, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        saved_tools,
                    )

        await conn.execute(
            """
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
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_mcp_tools_server_enabled ON mcp_tools(server_id, enabled);"
        )

    @staticmethod
    async def _migrate_usage_ledger_snapshots(
        conn: aiosqlite.Connection,
        *,
        backfill: bool = True,
    ) -> None:
        """Idempotently add indestructible snapshot columns and backfill usage_ledger."""
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'usage_ledger';"
        )
        row = await cur.fetchone()
        await cur.close()
        if row is None:
            return

        info_cur = await conn.execute("PRAGMA table_info(usage_ledger);")
        existing_cols = {str(col[1]) for col in await info_cur.fetchall()}
        await info_cur.close()

        migrations: list[tuple[str, str]] = [
            ("conversation_id", "ALTER TABLE usage_ledger ADD COLUMN conversation_id TEXT;"),
            (
                "conversation_title_snapshot",
                "ALTER TABLE usage_ledger ADD COLUMN conversation_title_snapshot TEXT NOT NULL DEFAULT '';",
            ),
            ("project_id", "ALTER TABLE usage_ledger ADD COLUMN project_id TEXT;"),
            (
                "project_name_snapshot",
                "ALTER TABLE usage_ledger ADD COLUMN project_name_snapshot TEXT NOT NULL DEFAULT '';",
            ),
            ("total_tokens", "ALTER TABLE usage_ledger ADD COLUMN total_tokens INTEGER NOT NULL DEFAULT 0;"),
            ("key_slot", "ALTER TABLE usage_ledger ADD COLUMN key_slot TEXT;"),
        ]
        added_any = False
        for col_name, ddl in migrations:
            if col_name not in existing_cols:
                await conn.execute(ddl)
                added_any = True

        if backfill:
            # Backfill total_tokens and missing snapshots from live routing_receipts/conversations/projects.
            await conn.execute(
                """
                UPDATE usage_ledger
                SET total_tokens = prompt_tokens + completion_tokens + reasoning_tokens
                WHERE total_tokens = 0 AND (prompt_tokens + completion_tokens + reasoning_tokens) > 0;
                """
            )
            tbl_cur = await conn.execute(
                """
                SELECT COUNT(*) FROM sqlite_master
                WHERE type = 'table' AND name IN ('routing_receipts', 'conversations', 'projects');
                """
            )
            tbl_cnt = int((await tbl_cur.fetchone() or [0])[0])
            await tbl_cur.close()
            if tbl_cnt == 3:
                await conn.execute(
                    """
                    UPDATE usage_ledger
                    SET
                        conversation_id = COALESCE(
                            conversation_id,
                            (SELECT rr.conversation_id FROM routing_receipts rr WHERE rr.id = usage_ledger.receipt_id)
                        ),
                        conversation_title_snapshot = CASE
                            WHEN conversation_title_snapshot = '' THEN COALESCE(
                                (
                                    SELECT c.title
                                    FROM routing_receipts rr
                                    JOIN conversations c ON c.id = rr.conversation_id
                                    WHERE rr.id = usage_ledger.receipt_id
                                ),
                                ''
                            )
                            ELSE conversation_title_snapshot
                        END,
                        project_id = COALESCE(
                            project_id,
                            (
                                SELECT c.project_id
                                FROM routing_receipts rr
                                JOIN conversations c ON c.id = rr.conversation_id
                                WHERE rr.id = usage_ledger.receipt_id
                            )
                        ),
                        project_name_snapshot = CASE
                            WHEN project_name_snapshot = '' THEN COALESCE(
                                (
                                    SELECT p.name
                                    FROM routing_receipts rr
                                    JOIN conversations c ON c.id = rr.conversation_id
                                    JOIN projects p ON p.id = c.project_id
                                    WHERE rr.id = usage_ledger.receipt_id
                                ),
                                ''
                            )
                            ELSE project_name_snapshot
                        END
                    WHERE receipt_id IS NOT NULL
                      AND (conversation_id IS NULL OR conversation_title_snapshot = '');
                    """
                )
        await conn.commit()
        if added_any:
            logger.info(
                "Migrated usage_ledger with snapshot & total_tokens columns.",
                extra={"event": "db_migrate_usage_ledger_snapshots"},
            )

    @staticmethod
    async def _migrate_orchestrator_three_tier(conn: aiosqlite.Connection) -> None:
        """Idempotently add strict_three_tier & SelfEditGuard columns to orchestrator tables."""
        run_cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'orchestrator_runs';"
        )
        has_runs = (await run_cur.fetchone()) is not None
        await run_cur.close()
        if has_runs:
            info_cur = await conn.execute("PRAGMA table_info(orchestrator_runs);")
            run_cols = {str(col[1]) for col in await info_cur.fetchall()}
            await info_cur.close()
            run_migrations = [
                (
                    "orchestration_mode",
                    "ALTER TABLE orchestrator_runs ADD COLUMN orchestration_mode TEXT NOT NULL DEFAULT 'strict_three_tier';",
                ),
                (
                    "max_review_cycles",
                    "ALTER TABLE orchestrator_runs ADD COLUMN max_review_cycles INTEGER NOT NULL DEFAULT 4;",
                ),
                (
                    "budget_limit_usd",
                    "ALTER TABLE orchestrator_runs ADD COLUMN budget_limit_usd REAL NOT NULL DEFAULT 5.0;",
                ),
                (
                    "is_self_repo",
                    "ALTER TABLE orchestrator_runs ADD COLUMN is_self_repo INTEGER NOT NULL DEFAULT 0;",
                ),
                (
                    "risk_level",
                    "ALTER TABLE orchestrator_runs ADD COLUMN risk_level TEXT NOT NULL DEFAULT 'NORMAL';",
                ),
                (
                    "immutable_core_hits_json",
                    "ALTER TABLE orchestrator_runs ADD COLUMN immutable_core_hits_json TEXT NOT NULL DEFAULT '[]';",
                ),
            ]
            for col_name, ddl in run_migrations:
                if col_name not in run_cols:
                    await conn.execute(ddl)

        task_cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'dag_tasks';"
        )
        has_tasks = (await task_cur.fetchone()) is not None
        await task_cur.close()
        if has_tasks:
            tinfo_cur = await conn.execute("PRAGMA table_info(dag_tasks);")
            task_cols = {str(col[1]) for col in await tinfo_cur.fetchall()}
            await tinfo_cur.close()
            task_migrations = [
                (
                    "tier_role",
                    "ALTER TABLE dag_tasks ADD COLUMN tier_role TEXT NOT NULL DEFAULT 'coder';",
                ),
                (
                    "tier_label",
                    "ALTER TABLE dag_tasks ADD COLUMN tier_label TEXT NOT NULL DEFAULT 'Кодер · Eco';",
                ),
                (
                    "review_cycle",
                    "ALTER TABLE dag_tasks ADD COLUMN review_cycle INTEGER NOT NULL DEFAULT 0;",
                ),
                (
                    "max_review_cycles",
                    "ALTER TABLE dag_tasks ADD COLUMN max_review_cycles INTEGER NOT NULL DEFAULT 4;",
                ),
                (
                    "reviewer_verdict",
                    "ALTER TABLE dag_tasks ADD COLUMN reviewer_verdict TEXT;",
                ),
                (
                    "review_history_json",
                    "ALTER TABLE dag_tasks ADD COLUMN review_history_json TEXT NOT NULL DEFAULT '[]';",
                ),
            ]
            for col_name, ddl in task_migrations:
                if col_name not in task_cols:
                    await conn.execute(ddl)
        await conn.commit()

    @staticmethod
    async def _migrate_stage4b_translation_columns(conn: aiosqlite.Connection) -> None:
        """Idempotently add native_language on models and translation metadata on routing_receipts."""
        m_cur = await conn.execute("PRAGMA table_info(models);")
        model_cols = {str(r[1]) for r in await m_cur.fetchall()}
        await m_cur.close()
        if model_cols and "native_language" not in model_cols:
            await conn.execute("ALTER TABLE models ADD COLUMN native_language TEXT;")

        r_cur = await conn.execute("PRAGMA table_info(routing_receipts);")
        receipt_cols = {str(r[1]) for r in await r_cur.fetchall()}
        await r_cur.close()
        if receipt_cols:
            receipt_migrations = [
                (
                    "translation_applied",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_applied INTEGER NOT NULL DEFAULT 0;",
                ),
                (
                    "translation_engine",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_engine TEXT;",
                ),
                (
                    "translation_provider",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_provider TEXT;",
                ),
                (
                    "translation_direction",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_direction TEXT;",
                ),
                (
                    "translation_tokens_saved",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_tokens_saved INTEGER NOT NULL DEFAULT 0;",
                ),
                (
                    "translation_round_trip",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_round_trip INTEGER NOT NULL DEFAULT 0;",
                ),
                (
                    "translation_skipped_reason",
                    "ALTER TABLE routing_receipts ADD COLUMN translation_skipped_reason TEXT;",
                ),
            ]
            for col_name, ddl in receipt_migrations:
                if col_name not in receipt_cols:
                    await conn.execute(ddl)
        await conn.commit()

    @staticmethod
    async def _migrate_stage5b_columns_and_tables(conn: aiosqlite.Connection) -> None:
        """Idempotently add origin_country, dlp_redacted_count, user_profile, and paired_devices."""
        p_cur = await conn.execute("PRAGMA table_info(providers);")
        prov_cols = {str(r[1]) for r in await p_cur.fetchall()}
        await p_cur.close()
        if prov_cols and "origin_country" not in prov_cols:
            await conn.execute("ALTER TABLE providers ADD COLUMN origin_country TEXT;")

        m_cur = await conn.execute("PRAGMA table_info(models);")
        model_cols = {str(r[1]) for r in await m_cur.fetchall()}
        await m_cur.close()
        if model_cols and "origin_country" not in model_cols:
            await conn.execute("ALTER TABLE models ADD COLUMN origin_country TEXT;")

        r_cur = await conn.execute("PRAGMA table_info(routing_receipts);")
        receipt_cols = {str(r[1]) for r in await r_cur.fetchall()}
        await r_cur.close()
        if receipt_cols and "dlp_redacted_count" not in receipt_cols:
            await conn.execute(
                "ALTER TABLE routing_receipts ADD COLUMN dlp_redacted_count INTEGER NOT NULL DEFAULT 0;"
            )

        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_profile (
                id                    TEXT PRIMARY KEY CHECK (id = 'owner'),
                display_name          TEXT NOT NULL DEFAULT 'Пользователь',
                avatar_initials       TEXT NOT NULL DEFAULT 'OH',
                node_name             TEXT NOT NULL DEFAULT 'Домашний ПК',
                remote_access_enabled INTEGER NOT NULL DEFAULT 0 CHECK (remote_access_enabled IN (0, 1)),
                updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS paired_devices (
                id           TEXT PRIMARY KEY,
                device_name  TEXT NOT NULL,
                token_hash   TEXT NOT NULL UNIQUE,
                created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                last_seen_at TEXT,
                last_ip      TEXT,
                revoked_at   TEXT
            );
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_paired_devices_hash ON paired_devices(token_hash, revoked_at);"
        )

        # Ensure owner profile singleton exists
        prof_cur = await conn.execute("SELECT id FROM user_profile WHERE id = 'owner';")
        has_owner = await prof_cur.fetchone()
        await prof_cur.close()
        if has_owner is None:
            default_node = socket.gethostname().strip() or "Домашний ПК"
            await conn.execute(
                """
                INSERT INTO user_profile (id, display_name, avatar_initials, node_name, remote_access_enabled, updated_at)
                VALUES ('owner', 'Пользователь', 'OH', ?, 0, ?);
                """,
                (default_node, utc_now_iso()),
            )
        await conn.commit()

    @staticmethod
    async def _migrate_stage6a_catalog_and_multikey(conn: aiosqlite.Connection) -> None:
        """Idempotently add Stage 6A discovered_models, provider_key_pool, and provider/ledger columns."""
        p_cur = await conn.execute("PRAGMA table_info(providers);")
        prov_cols = {str(r[1]) for r in await p_cur.fetchall()}
        await p_cur.close()
        if prov_cols:
            if "is_free_tier" not in prov_cols:
                await conn.execute(
                    "ALTER TABLE providers ADD COLUMN is_free_tier INTEGER NOT NULL DEFAULT 0;"
                )
            if "is_custom" not in prov_cols:
                await conn.execute(
                    "ALTER TABLE providers ADD COLUMN is_custom INTEGER NOT NULL DEFAULT 0;"
                )

        u_cur = await conn.execute("PRAGMA table_info(usage_ledger);")
        u_cols = {str(r[1]) for r in await u_cur.fetchall()}
        await u_cur.close()
        if u_cols and "key_slot" not in u_cols:
            await conn.execute("ALTER TABLE usage_ledger ADD COLUMN key_slot TEXT;")

        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS discovered_models (
                id               TEXT PRIMARY KEY,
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
            """
        )
        dm_cur = await conn.execute("PRAGMA table_info(discovered_models);")
        dm_cols = {str(r[1]) for r in await dm_cur.fetchall()}
        await dm_cur.close()
        if dm_cols:
            if "quality_rank" not in dm_cols:
                await conn.execute(
                    "ALTER TABLE discovered_models ADD COLUMN quality_rank INTEGER NOT NULL DEFAULT 50;"
                )
            if "is_dynamic" not in dm_cols:
                await conn.execute(
                    "ALTER TABLE discovered_models ADD COLUMN is_dynamic INTEGER NOT NULL DEFAULT 0;"
                )

        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS provider_key_pool (
                id                 TEXT PRIMARY KEY,
                provider_id        TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
                key_slot           TEXT NOT NULL,
                slot_index         INTEGER NOT NULL CHECK (slot_index >= 1),
                secret_ref         TEXT NOT NULL,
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
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_discovered_models_filter ON discovered_models(provider_id, is_free, tier, enabled);"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_provider_key_pool_prov ON provider_key_pool(provider_id, slot_index);"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_ledger_prov_key ON usage_ledger(provider_id, key_slot, created_at);"
        )
        await conn.commit()

    async def _migrate_stage6b_web_bridge(self, conn: aiosqlite.Connection) -> None:
        """Idempotently add Stage 6B web_bridge_settings, web_bridge_adapters, and receipt transport columns."""
        rr_cur = await conn.execute("PRAGMA table_info(routing_receipts);")
        rr_cols = {str(r[1]) for r in await rr_cur.fetchall()}
        await rr_cur.close()
        if rr_cols:
            if "transport_used" not in rr_cols:
                await conn.execute(
                    "ALTER TABLE routing_receipts ADD COLUMN transport_used TEXT NOT NULL DEFAULT 'api';"
                )
            if "arbiter_reason" not in rr_cols:
                await conn.execute(
                    "ALTER TABLE routing_receipts ADD COLUMN arbiter_reason TEXT;"
                )

        await conn.execute(
            """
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
            """
        )
        await conn.execute(
            """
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
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_web_bridge_adapters_enabled ON web_bridge_adapters(enabled, is_builtin);"
        )

        default_profile_dir = str((self.db_path.parent.parent / "browser_profile").resolve())
        wb_cur = await conn.execute("SELECT id, playwright_user_data_dir FROM web_bridge_settings WHERE id = 'default';")
        wb_row = await wb_cur.fetchone()
        await wb_cur.close()
        if wb_row is None:
            await conn.execute(
                """
                INSERT INTO web_bridge_settings (
                    id, arbiter_policy, playwright_enabled, playwright_headless,
                    playwright_user_data_dir, playwright_cdp_url, playwright_max_concurrent_tabs, updated_at
                ) VALUES ('default', 'auto', 0, 0, ?, NULL, 2, ?);
                """,
                (default_profile_dir, utc_now_iso()),
            )
        elif not str(wb_row[1] or "").strip():
            await conn.execute(
                "UPDATE web_bridge_settings SET playwright_user_data_dir = ? WHERE id = 'default';",
                (default_profile_dir,),
            )
        await conn.commit()

    @staticmethod
    async def _migrate_stage7a_gateway_keys(conn: aiosqlite.Connection) -> None:
        """Idempotently add Stage 7A gateway_api_keys table and lookup index."""
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS gateway_api_keys (
                id               TEXT PRIMARY KEY,
                name             TEXT NOT NULL,
                key_prefix       TEXT NOT NULL,
                key_hash         TEXT NOT NULL UNIQUE,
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
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_gateway_api_keys_hash ON gateway_api_keys(key_hash, revoked_at);"
        )
        await conn.commit()

    @staticmethod
    async def _migrate_pipeline_artifacts_html_check(conn: aiosqlite.Connection) -> None:
        """Safely migrate legacy Stages 0-4 pipeline_artifacts CHECK constraint to include 'html'."""
        cur = await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'pipeline_artifacts';"
        )
        row = await cur.fetchone()
        await cur.close()
        if row is None or row[0] is None:
            return
        ddl = str(row[0])
        if "'html'" in ddl:
            return

        await conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            await conn.execute("ALTER TABLE pipeline_artifacts RENAME TO _pipeline_artifacts_legacy;")
            await conn.execute(
                """
                CREATE TABLE pipeline_artifacts (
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
                """
            )
            await conn.execute(
                """
                INSERT INTO pipeline_artifacts (
                    id, pipeline_run_id, project_id, artifact_type, mime_type,
                    file_path, size_bytes, sha256, pinned, metadata_json, expires_at, created_at
                )
                SELECT
                    id, pipeline_run_id, project_id, artifact_type, mime_type,
                    file_path, size_bytes, sha256, pinned, metadata_json, expires_at, created_at
                FROM _pipeline_artifacts_legacy;
                """
            )
            await conn.execute("DROP TABLE _pipeline_artifacts_legacy;")
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_artifacts_run_pinned ON pipeline_artifacts(pipeline_run_id, pinned);"
            )
            await conn.commit()
            logger.info(
                "Migrated pipeline_artifacts CHECK constraint to support 'html' artifact_type.",
                extra={"event": "db_migrate_pipeline_artifacts_html"},
            )
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.execute("PRAGMA foreign_keys = ON;")

    async def open_connection(self) -> aiosqlite.Connection:
        """Open a configured SQLite connection; caller MUST close it cleanly."""
        conn = await aiosqlite.connect(str(self.db_path))
        try:
            conn.row_factory = aiosqlite.Row
            await apply_connection_pragmas(conn)
            if self.sqlite_vec_available:
                await try_load_sqlite_vec(conn)
            return conn
        except BaseException:
            await conn.close()
            raise

    async def seed_registry(
        self,
        registry: ProvidersRegistryConfig,
        *,
        include_mock: bool = False,
    ) -> None:
        """Sync proxy_profiles, providers, models, quota_buckets, and circuit_breakers into SQLite."""
        providers = list(registry.providers)
        if include_mock:
            if all(p.id != "mock" for p in providers):
                providers.append(build_builtin_mock_provider())
            if all(p.id != "mock_cli" for p in providers):
                providers.append(build_builtin_mock_cli_provider())

        conn = await self.open_connection()
        try:
            now = utc_now_iso()
            for profile in registry.proxy_profiles:
                pool_json = json.dumps(
                    [node.model_dump() for node in profile.pool_nodes],
                    ensure_ascii=False,
                )
                await conn.execute(
                    """
                    INSERT INTO proxy_profiles (
                        id, name, proxy_policy, scheme, host, port, credential_ref,
                        expected_country, expected_ip_cidr, pool_nodes_json,
                        geo_check_ttl_sec, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        proxy_policy = excluded.proxy_policy,
                        scheme = excluded.scheme,
                        host = excluded.host,
                        port = excluded.port,
                        credential_ref = excluded.credential_ref,
                        expected_country = excluded.expected_country,
                        expected_ip_cidr = excluded.expected_ip_cidr,
                        pool_nodes_json = excluded.pool_nodes_json,
                        geo_check_ttl_sec = excluded.geo_check_ttl_sec,
                        updated_at = excluded.updated_at
                    """,
                    (
                        profile.id,
                        profile.name,
                        profile.proxy_policy.value,
                        profile.scheme,
                        profile.host,
                        profile.port,
                        profile.credential_ref,
                        profile.expected_country,
                        profile.expected_ip_cidr,
                        pool_json,
                        profile.geo_check_ttl_sec,
                        now,
                    ),
                )

            for provider in providers:
                cli_json = json.dumps(
                    provider.cli_config.model_dump() if provider.cli_config else {},
                    ensure_ascii=False,
                )
                handoff_json = json.dumps(
                    provider.handoff_config.model_dump() if provider.handoff_config else {},
                    ensure_ascii=False,
                )
                await conn.execute(
                    """
                    INSERT INTO providers (
                        id, display_name, contour, enabled, proxy_policy, proxy_profile_id,
                        geo_pin_country, origin_country, secret_ref, base_url, runtime_endpoint, health,
                        cli_config_json, handoff_config_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        display_name = excluded.display_name,
                        contour = excluded.contour,
                        proxy_policy = excluded.proxy_policy,
                        proxy_profile_id = excluded.proxy_profile_id,
                        geo_pin_country = excluded.geo_pin_country,
                        origin_country = excluded.origin_country,
                        secret_ref = excluded.secret_ref,
                        base_url = excluded.base_url,
                        runtime_endpoint = excluded.runtime_endpoint,
                        cli_config_json = excluded.cli_config_json,
                        handoff_config_json = excluded.handoff_config_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        provider.id,
                        provider.display_name,
                        provider.contour.value,
                        1 if provider.enabled else 0,
                        provider.proxy_policy.value,
                        provider.proxy_profile_id,
                        provider.geo_pin_country,
                        provider.origin_country,
                        provider.secret_ref,
                        provider.base_url,
                        provider.runtime_endpoint,
                        ProviderHealth.HEALTHY.value,
                        cli_json,
                        handoff_json,
                        now,
                    ),
                )

                for model in provider.models:
                    model_id = f"{provider.id}/{model.slug}"
                    effective_model_origin = model.origin_country or provider.origin_country
                    await conn.execute(
                        """
                        INSERT INTO models (
                            id, provider_id, model_slug, display_name, cost_tier,
                            modalities_json, context_window, max_output_tokens, currency,
                            billing_unit, input_price, output_price, unit_price,
                            role_tags_json, native_language, origin_country,
                            supported_categories_json, latency_class, enabled
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            display_name = excluded.display_name,
                            cost_tier = excluded.cost_tier,
                            modalities_json = excluded.modalities_json,
                            context_window = excluded.context_window,
                            max_output_tokens = excluded.max_output_tokens,
                            currency = excluded.currency,
                            billing_unit = excluded.billing_unit,
                            input_price = excluded.input_price,
                            output_price = excluded.output_price,
                            unit_price = excluded.unit_price,
                            role_tags_json = excluded.role_tags_json,
                            native_language = excluded.native_language,
                            origin_country = excluded.origin_country,
                            supported_categories_json = excluded.supported_categories_json,
                            latency_class = excluded.latency_class
                        """,
                        (
                            model_id,
                            provider.id,
                            model.slug,
                            model.display_name,
                            model.cost_tier.value,
                            json.dumps(model.modalities, ensure_ascii=False),
                            model.context_window,
                            model.max_output_tokens,
                            model.currency,
                            model.billing_unit,
                            model.input_price,
                            model.output_price,
                            model.unit_price,
                            json.dumps(model.role_tags, ensure_ascii=False),
                            model.native_language,
                            effective_model_origin,
                            json.dumps(model.supported_categories),
                            model.latency_class,
                            1 if model.enabled else 0,
                        ),
                    )

                    is_free_seed = (
                        model.cost_tier == CostTier.LOCAL_FREE
                        or ":free" in model.slug.lower()
                        or (
                            model.currency == "NONE"
                            and model.input_price == 0.0
                            and model.output_price == 0.0
                            and model.unit_price == 0.0
                        )
                    )
                    if is_free_seed:
                        disc_tier = "local_free"
                    elif model.cost_tier == CostTier.FLAGSHIP_API:
                        disc_tier = "flagship_api"
                    elif model.cost_tier == CostTier.SUBSCRIPTION:
                        disc_tier = "balanced"
                    else:
                        disc_tier = "cheap_api"

                    raw_origin = (effective_model_origin or "").strip().upper()
                    if raw_origin in {"US", "CN", "EU", "RU", "LOCAL"}:
                        disc_origin = raw_origin
                    elif provider.contour == Contour.LOCAL_RUNTIME:
                        disc_origin = "LOCAL"
                    else:
                        disc_origin = "US"

                    role_set = {r.lower() for r in model.role_tags}
                    if model.cost_tier == CostTier.FLAGSHIP_API or "flagship_reasoning" in role_set:
                        seed_rank = 90
                    elif "triage_fast" in role_set or "general_fast" in role_set or "general_eco" in role_set:
                        seed_rank = 50
                    elif "reasoning" in role_set or "code_planner" in role_set:
                        seed_rank = 75
                    else:
                        seed_rank = 62

                    await conn.execute(
                        """
                        INSERT INTO discovered_models (
                            id, provider_id, model_slug, display_name, tier, is_free,
                            context_length, supports_tools, supports_vision, origin_country,
                            avg_ttft_ms, health_score, quality_rank, is_dynamic, last_seen_at, enabled
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 1.0, ?, 0, ?, ?)
                        ON CONFLICT(id) DO NOTHING;
                        """,
                        (
                            model_id,
                            provider.id,
                            model.slug,
                            model.display_name,
                            disc_tier,
                            1 if is_free_seed else 0,
                            model.context_window,
                            1 if "tool_use" in model.modalities else 0,
                            1 if "vision" in model.modalities else 0,
                            disc_origin,
                            seed_rank,
                            now,
                            1 if model.enabled else 0,
                        ),
                    )

                # Ensure default circuit breaker row exists for provider (provider-level).
                cb_id = f"cb:{provider.id}"
                await conn.execute(
                    """
                    INSERT INTO circuit_breakers (
                        id, provider_id, model_id, state, failure_count,
                        failure_threshold, consecutive_successes, geo_blocked, updated_at
                    ) VALUES (?, ?, NULL, ?, 0, ?, 0, 0, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        failure_threshold = excluded.failure_threshold
                    """,
                    (
                        cb_id,
                        provider.id,
                        CircuitState.CLOSED.value,
                        provider.circuit_breaker.failure_threshold,
                        now,
                    ),
                )

                # Seed quota buckets from provider quota config.
                if provider.quota.windows:
                    for window in provider.quota.windows:
                        qb_id = f"qb:{provider.id}:{window.window_name}"
                        await conn.execute(
                            """
                            INSERT INTO quota_buckets (
                                id, provider_id, model_id, quota_mode, window_name,
                                window_seconds, limit_units, used_units, budget_currency,
                                budget_limit, budget_spent, updated_at
                            ) VALUES (?, ?, NULL, ?, ?, ?, ?, 0.0, ?, ?, 0.0, ?)
                            ON CONFLICT(id) DO UPDATE SET
                                quota_mode = excluded.quota_mode,
                                window_seconds = excluded.window_seconds,
                                limit_units = excluded.limit_units,
                                budget_currency = excluded.budget_currency,
                                budget_limit = excluded.budget_limit
                            """,
                            (
                                qb_id,
                                provider.id,
                                provider.quota.quota_mode.value,
                                window.window_name,
                                window.window_seconds,
                                window.limit_units,
                                provider.quota.budget_currency,
                                provider.quota.monthly_budget,
                                now,
                            ),
                        )
                else:
                    window_name = (
                        "monthly_budget"
                        if provider.quota.quota_mode == QuotaMode.EXACT_API
                        else "unlimited_local"
                    )
                    qb_id = f"qb:{provider.id}:{window_name}"
                    await conn.execute(
                        """
                        INSERT INTO quota_buckets (
                            id, provider_id, model_id, quota_mode, window_name,
                            window_seconds, limit_units, used_units, budget_currency,
                            budget_limit, budget_spent, updated_at
                        ) VALUES (?, ?, NULL, ?, ?, 2592000, 0.0, 0.0, ?, ?, 0.0, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            quota_mode = excluded.quota_mode,
                            budget_currency = excluded.budget_currency,
                            budget_limit = excluded.budget_limit
                        """,
                        (
                            qb_id,
                            provider.id,
                            provider.quota.quota_mode.value,
                            window_name,
                            provider.quota.budget_currency,
                            provider.quota.monthly_budget,
                            now,
                        ),
                    )

                lim_5h, lim_7d, lim_30d, lim_rpm, lim_rpd = _default_provider_limits(provider)
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO provider_limit_profiles (
                        provider_id, limit_5h_tokens, limit_7d_tokens, limit_30d_tokens,
                        rpm_limit, rpd_requests, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (provider.id, lim_5h, lim_7d, lim_30d, lim_rpm, lim_rpd, now),
                )

            await conn.commit()
        finally:
            await conn.close()


class AuditLogger:
    """Append-only hash-chained audit writer backed by SQLite audit_logs."""

    def __init__(self, db: DatabaseManager, redactor: SecretRedactor) -> None:
        self._db = db
        self._redactor = redactor

    async def log_event(
        self,
        event_type: str,
        actor: str,
        severity: AuditSeverity = AuditSeverity.INFO,
        target_type: str | None = None,
        target_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        """Append a redacted audit event with cryptographic hash-chain."""
        safe_payload = self._redactor.redact_obj(payload or {})
        payload_json = json.dumps(safe_payload, ensure_ascii=False, sort_keys=True)
        entry_id = uuid4().hex
        created_at = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            cursor = await conn.execute(
                "SELECT seq_no, entry_hash FROM audit_logs ORDER BY seq_no DESC LIMIT 1;"
            )
            last_row = await cursor.fetchone()
            await cursor.close()

            if last_row is None:
                seq_no = 1
                prev_hash = GENESIS_HASH
            else:
                seq_no = int(last_row["seq_no"]) + 1
                prev_hash = str(last_row["entry_hash"])

            entry_hash = compute_audit_entry_hash(
                prev_hash=prev_hash,
                created_at=created_at,
                event_type=event_type,
                actor=actor,
                payload_json=payload_json,
            )

            await conn.execute(
                """
                INSERT INTO audit_logs (
                    id, seq_no, created_at, event_type, actor, severity,
                    target_type, target_id, payload_json, prev_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    seq_no,
                    created_at,
                    event_type,
                    actor,
                    severity.value,
                    target_type,
                    target_id,
                    payload_json,
                    prev_hash,
                    entry_hash,
                ),
            )
            await conn.commit()
            return AuditLogEntry(
                id=entry_id,
                seq_no=seq_no,
                created_at=created_at,
                event_type=event_type,
                actor=actor,
                severity=severity,
                target_type=target_type,
                target_id=target_id,
                payload=safe_payload,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()

    async def list_entries(
        self,
        *,
        severity: AuditSeverity | None = None,
        limit: int = 100,
    ) -> list[AuditLogEntry]:
        conn = await self._db.open_connection()
        try:
            if severity is not None:
                cursor = await conn.execute(
                    """
                    SELECT * FROM audit_logs
                    WHERE severity = ?
                    ORDER BY seq_no DESC
                    LIMIT ?
                    """,
                    (severity.value, limit),
                )
            else:
                cursor = await conn.execute(
                    "SELECT * FROM audit_logs ORDER BY seq_no DESC LIMIT ?",
                    (limit,),
                )
            rows = await cursor.fetchall()
            await cursor.close()
            return [
                AuditLogEntry(
                    id=str(row["id"]),
                    seq_no=int(row["seq_no"]),
                    created_at=str(row["created_at"]),
                    event_type=str(row["event_type"]),
                    actor=str(row["actor"]),
                    severity=AuditSeverity(str(row["severity"])),
                    target_type=row["target_type"],
                    target_id=row["target_id"],
                    payload=json.loads(str(row["payload_json"])),
                    prev_hash=str(row["prev_hash"]),
                    entry_hash=str(row["entry_hash"]),
                )
                for row in rows
            ]
        finally:
            await conn.close()

    async def verify_chain(self) -> tuple[bool, int, int | None, str | None]:
        """Verify sequential order and SHA-256 hash links of all audit_logs."""
        conn = await self._db.open_connection()
        try:
            cursor = await conn.execute("SELECT * FROM audit_logs ORDER BY seq_no ASC;")
            rows = list(await cursor.fetchall())
            await cursor.close()
        finally:
            await conn.close()

        expected_prev = GENESIS_HASH
        expected_seq = 1
        for row in rows:
            seq_no = int(row["seq_no"])
            if seq_no != expected_seq:
                return False, len(rows), seq_no, f"Sequence gap: expected {expected_seq}, got {seq_no}"
            if str(row["prev_hash"]) != expected_prev:
                return False, len(rows), seq_no, "prev_hash mismatch"
            recomputed = compute_audit_entry_hash(
                prev_hash=str(row["prev_hash"]),
                created_at=str(row["created_at"]),
                event_type=str(row["event_type"]),
                actor=str(row["actor"]),
                payload_json=str(row["payload_json"]),
            )
            if str(row["entry_hash"]) != recomputed:
                return False, len(rows), seq_no, "entry_hash mismatch"
            expected_prev = recomputed
            expected_seq += 1

        return True, len(rows), None, None


def check_sync_sqlite_audit_immutable(db_path: Path) -> tuple[bool, bool]:
    """Utility helper verifying UPDATE and DELETE triggers on audit_logs."""
    conn = sqlite3.connect(str(db_path))
    update_blocked = False
    delete_blocked = False
    try:
        try:
            conn.execute("UPDATE audit_logs SET actor = 'tamper';")
        except sqlite3.DatabaseError:
            update_blocked = True
        try:
            conn.execute("DELETE FROM audit_logs;")
        except sqlite3.DatabaseError:
            delete_blocked = True
    finally:
        conn.close()
    return update_blocked, delete_blocked
