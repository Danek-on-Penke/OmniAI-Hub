"""Contract tests for SQLite WAL initialization, sqlite-vec fallback, audit triggers, and seeding."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.database import (
    AuditLogger,
    DatabaseManager,
    check_sync_sqlite_audit_immutable,
)
from app.core.models import AuditSeverity
from app.core.security import SecretRedactor
from app.core.yaml_loader import load_providers_config


@pytest.mark.asyncio
async def test_database_initializes_wal_tables_triggers_and_seeding(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    schema_sql = settings.repo_root / "schemas" / "database.sql"

    db = DatabaseManager(db_path=settings.effective_db_path, schema_sql_path=schema_sql)
    vec_loaded = await db.initialize()
    assert vec_loaded is True  # sqlite-vec is installed in backend/.venv

    # Verify WAL journal mode and presence of canonical tables
    conn = sqlite3.connect(str(db.db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view');"
            ).fetchall()
        }
        expected = {
            "projects",
            "proxy_profiles",
            "providers",
            "models",
            "quota_buckets",
            "circuit_breakers",
            "conversations",
            "messages",
            "routing_receipts",
            "orchestrator_runs",
            "dag_tasks",
            "worktrees",
            "pipeline_runs",
            "pipeline_artifacts",
            "handoff_clients",
            "handoff_sessions",
            "obsidian_notes",
            "obsidian_chunks",
            "obsidian_chunks_fts",
            "obsidian_chunks_vec",
            "skills",
            "mcp_servers",
            "usage_ledger",
            "approval_requests",
            "audit_logs",
        }
        assert expected.issubset(tables)
    finally:
        conn.close()

    # Seed providers & verify mock provider is present
    providers_cfg = load_providers_config(settings)
    await db.seed_registry(providers_cfg, include_mock=True)

    check_conn = await db.open_connection()
    try:
        cur = await check_conn.execute("SELECT COUNT(*) FROM providers;")
        provider_count = (await cur.fetchone())[0]
        await cur.close()
        assert provider_count >= len(providers_cfg.providers) + 1

        cur_mock = await check_conn.execute("SELECT id, contour FROM providers WHERE id = 'mock';")
        mock_row = await cur_mock.fetchone()
        await cur_mock.close()
        assert mock_row is not None
        assert mock_row["contour"] == "direct_api"
    finally:
        await check_conn.close()

    # Audit log append-only triggers + hash chain + secret redaction
    redactor = SecretRedactor()
    redactor.register_secret("secret-audit-leak-1234", hint="test_secret")
    audit = AuditLogger(db=db, redactor=redactor)

    e1 = await audit.log_event(
        event_type="APP_BOOT",
        actor="system",
        severity=AuditSeverity.INFO,
        payload={"note": "Boot with secret-audit-leak-1234"},
    )
    e2 = await audit.log_event(
        event_type="SECRET_UPDATED",
        actor="user",
        severity=AuditSeverity.INFO,
        target_type="provider",
        target_id="openai",
        payload={"ok": True},
    )
    assert e1.seq_no == 1
    assert e2.seq_no == 2
    assert e2.prev_hash == e1.entry_hash
    assert "secret-audit-leak-1234" not in str(e1.payload)

    valid, count, broken_seq, reason = await audit.verify_chain()
    assert valid is True
    assert count == 2
    assert broken_seq is None
    assert reason is None

    update_blocked, delete_blocked = check_sync_sqlite_audit_immutable(db.db_path)
    assert update_blocked is True
    assert delete_blocked is True


@pytest.mark.asyncio
async def test_database_sqlite_vec_fallback_warns_without_crashing(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    schema_sql = settings.repo_root / "schemas" / "database.sql"
    db = DatabaseManager(db_path=settings.effective_db_path, schema_sql_path=schema_sql)

    with caplog.at_level(logging.WARNING, logger="omniai.database"):
        vec_loaded = await db.initialize(force_disable_vec=True)

    assert vec_loaded is False
    assert db.sqlite_vec_available is False

    conn = sqlite3.connect(str(db.db_path))
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table';").fetchall()
        }
        assert "audit_logs" in tables
        assert "usage_ledger" in tables
        assert "obsidian_chunks_fts" in tables
        assert "obsidian_chunks_vec" not in tables
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_legacy_pipeline_artifacts_table_migrates_for_html_type(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    schema_sql = settings.repo_root / "schemas" / "database.sql"

    # Simulate legacy Stages 0-4 DB without 'html' in CHECK constraint
    legacy_conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        legacy_conn.executescript(
            """
            CREATE TABLE pipeline_runs (
                id TEXT PRIMARY KEY,
                pipeline_id TEXT NOT NULL,
                project_id TEXT,
                conversation_id TEXT,
                status TEXT NOT NULL DEFAULT 'PENDING',
                current_stage TEXT,
                inputs_json TEXT NOT NULL DEFAULT '{}',
                stage_outputs_json TEXT NOT NULL DEFAULT '{}',
                error_message TEXT,
                total_cost_usd REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z',
                updated_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z',
                completed_at TEXT
            );
            CREATE TABLE pipeline_artifacts (
                id TEXT PRIMARY KEY,
                pipeline_run_id TEXT REFERENCES pipeline_runs(id) ON DELETE CASCADE,
                project_id TEXT,
                artifact_type TEXT NOT NULL CHECK (artifact_type IN ('markdown', 'audio', 'image', 'video', '3d_model', 'pdf', 'pptx', 'json', 'stems_bundle')),
                mime_type TEXT NOT NULL,
                file_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                sha256 TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                expires_at TEXT,
                created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'
            );
            INSERT INTO pipeline_runs (id, pipeline_id, status) VALUES ('r1', 'slides_deck', 'COMPLETED');
            INSERT INTO pipeline_artifacts (id, pipeline_run_id, artifact_type, mime_type, file_path, size_bytes, sha256)
            VALUES ('a1', 'r1', 'markdown', 'text/markdown', '2026-01/r1/slides.md', 10, 'abc');
            """
        )
        legacy_conn.commit()
    finally:
        legacy_conn.close()

    db = DatabaseManager(db_path=settings.effective_db_path, schema_sql_path=schema_sql)
    await db.initialize()

    check_conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        check_conn.execute(
            """
            INSERT INTO pipeline_artifacts (id, pipeline_run_id, artifact_type, mime_type, file_path, size_bytes, sha256)
            VALUES ('a2', 'r1', 'html', 'text/html', '2026-01/r1/slides.html', 20, 'def');
            """
        )
        cnt = check_conn.execute("SELECT COUNT(*) FROM pipeline_artifacts;").fetchone()[0]
        assert cnt == 2
    finally:
        check_conn.close()
