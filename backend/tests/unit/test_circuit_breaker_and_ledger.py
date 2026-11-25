"""Unit tests for Circuit Breaker FSM transitions and QuotaLedger / usage_ledger accounting."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import CircuitState, CostTier, ProviderModel
from app.core.security import SecretRedactor
from app.core.yaml_loader import load_providers_config
from app.providers.circuit_breaker import CircuitBreakerService
from app.providers.quota_ledger import QuotaLedgerService


@pytest.mark.asyncio
async def test_circuit_breaker_fsm_cooldown_half_open_and_reset(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    await db.initialize()
    await db.seed_registry(load_providers_config(settings), include_mock=True)

    redactor = SecretRedactor()
    audit = AuditLogger(db=db, redactor=redactor)
    cb = CircuitBreakerService(db=db, audit=audit, redactor=redactor)

    # 2 generic errors keep CLOSED (threshold=3), 3rd opens it
    s1 = await cb.record_failure("deepseek", status_code=500, error_code="HTTP_500", message="err1")
    s2 = await cb.record_failure("deepseek", status_code=500, error_code="HTTP_500", message="err2")
    assert s1 == CircuitState.CLOSED
    assert s2 == CircuitState.CLOSED

    s3 = await cb.record_failure("deepseek", status_code=500, error_code="HTTP_500", message="err3")
    assert s3 == CircuitState.OPEN
    ok, state, _ = await cb.can_execute("deepseek")
    assert ok is False
    assert state == CircuitState.OPEN

    # Fast-forward cooldown_until into the past to verify OPEN -> HALF_OPEN -> CLOSED
    past_iso = (datetime.now(tz=UTC) - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
    conn = await db.open_connection()
    try:
        await conn.execute(
            "UPDATE circuit_breakers SET cooldown_until = ? WHERE provider_id = 'deepseek';",
            (past_iso,),
        )
        await conn.commit()
    finally:
        await conn.close()

    ok_probe, state_probe, _ = await cb.can_execute("deepseek")
    assert ok_probe is True
    assert state_probe == CircuitState.HALF_OPEN

    await cb.record_success("deepseek")
    ok_after, state_after, _ = await cb.can_execute("deepseek")
    assert ok_after is True
    assert state_after == CircuitState.CLOSED


@pytest.mark.asyncio
async def test_quota_ledger_writes_usage_ledger_and_updates_buckets(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    await db.initialize()
    await db.seed_registry(load_providers_config(settings), include_mock=True)

    ledger = QuotaLedgerService(db=db, fx_usd_rub=100.0)
    rub_model = ProviderModel(
        id="gigachat/GigaChat-Max",
        provider_id="gigachat",
        model_slug="GigaChat-Max",
        display_name="GigaChat Max",
        cost_tier=CostTier.CHEAP_API,
        modalities=["text"],
        context_window=128000,
        max_output_tokens=8192,
        currency="RUB",
        billing_unit="per_1m_tokens",
        input_price=150.0,
        output_price=150.0,
        unit_price=0.0,
        latency_class="fast",
        enabled=True,
    )

    usage = await ledger.record_usage(
        provider_id="gigachat",
        model=rub_model,
        receipt_id=None,
        category_id=1,
        prompt_tokens=1000,
        completion_tokens=1000,
        latency_ms=250,
    )
    # 2000 tokens * 150 RUB / 1M = 0.3 RUB -> 0.003 USD at fx=100
    assert usage.cost_rub == pytest.approx(0.3, rel=1e-4)
    assert usage.cost_usd == pytest.approx(0.003, rel=1e-4)

    conn = sqlite3.connect(str(db.db_path))
    try:
        row = conn.execute("SELECT provider_id, cost_rub, cost_usd FROM usage_ledger;").fetchone()
        assert row is not None
        assert row[0] == "gigachat"
        assert row[1] == pytest.approx(0.3, rel=1e-4)
    finally:
        conn.close()

    # Heuristic window calibration test on codex_cli
    cal = await ledger.calibrate_quota(
        provider_id="codex_cli",
        window_name="window_3h",
        used_units=45.0,
    )
    assert cal.used_units == 45.0
    has_q, reason = await ledger.has_available_quota("codex_cli")
    assert has_q is False
    assert reason is not None and "window_3h" in reason
