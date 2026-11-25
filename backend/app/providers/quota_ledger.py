"""Billing ledger (usage_ledger) and quota tracking (quota_buckets)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.core.database import DatabaseManager
from app.core.models import (
    MessageUsage,
    ProviderModel,
    QuotaBucketStatus,
    QuotaMode,
    WsDirection,
    WsEventType,
    utc_now_iso,
)

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    normalized = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def compute_message_cost(
    *,
    model: ProviderModel,
    prompt_tokens: int,
    completion_tokens: int,
    fx_usd_rub: float,
) -> tuple[str, float, float, float]:
    """Compute (original_currency, original_cost, cost_usd, cost_rub)."""
    if model.currency == "NONE" or model.billing_unit == "subscription_included":
        return "NONE", 0.0, 0.0, 0.0

    if model.billing_unit == "per_1m_tokens":
        original_cost = (
            (prompt_tokens / 1_000_000.0) * model.input_price
            + (completion_tokens / 1_000_000.0) * model.output_price
        )
    elif model.billing_unit == "per_request":
        original_cost = model.unit_price
    else:
        original_cost = model.unit_price

    original_cost = round(original_cost, 8)
    if model.currency == "USD":
        cost_usd = original_cost
        cost_rub = round(original_cost * fx_usd_rub, 6)
    elif model.currency == "RUB":
        cost_rub = original_cost
        cost_usd = round(original_cost / fx_usd_rub, 8) if fx_usd_rub > 0 else 0.0
    else:
        cost_usd = 0.0
        cost_rub = 0.0

    return model.currency, original_cost, cost_usd, cost_rub


class QuotaLedgerService:
    """Persists token/cost accounting into usage_ledger and updates quota_buckets."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        fx_usd_rub: float = 98.5,
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._db = db
        self._fx_usd_rub = fx_usd_rub
        self._ws_emit = ws_emit

    def set_ws_emitter(self, ws_emit: WsEmitCallback) -> None:
        self._ws_emit = ws_emit

    @property
    def fx_usd_rub(self) -> float:
        return self._fx_usd_rub

    async def has_available_quota(self, provider_id: str) -> tuple[bool, str | None]:
        """Check whether provider has remaining quota or budget."""
        now_dt = datetime.now(tz=UTC)
        now_iso = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM quota_buckets WHERE provider_id = ?;",
                (provider_id,),
            )
            rows = list(await cur.fetchall())
            await cur.close()

            for row in rows:
                mode = QuotaMode(str(row["quota_mode"]))
                if mode == QuotaMode.UNLIMITED_LOCAL:
                    continue

                reset_dt = _parse_iso(row["reset_at"])
                if reset_dt is not None and now_dt >= reset_dt:
                    # Window expired: reset used_units cleanly.
                    await conn.execute(
                        "UPDATE quota_buckets SET used_units = 0.0, reset_at = NULL, updated_at = ? WHERE id = ?;",
                        (now_iso, row["id"]),
                    )
                    await conn.commit()
                    continue

                if mode == QuotaMode.HEURISTIC_WINDOW:
                    limit_units = float(row["limit_units"] or 0.0)
                    used_units = float(row["used_units"] or 0.0)
                    if limit_units > 0 and used_units >= limit_units:
                        return False, f"Quota window {row['window_name']} exhausted ({used_units}/{limit_units})"

                if mode == QuotaMode.EXACT_API:
                    budget_limit = float(row["budget_limit"] or 0.0)
                    budget_spent = float(row["budget_spent"] or 0.0)
                    if budget_limit > 0 and budget_spent >= budget_limit:
                        return False, f"Monthly budget exhausted ({budget_spent:.4f}/{budget_limit:.2f})"

            return True, None
        finally:
            await conn.close()

    async def record_usage(
        self,
        *,
        provider_id: str,
        model: ProviderModel,
        receipt_id: str | None,
        category_id: int,
        prompt_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int = 0,
        latency_ms: int = 0,
        escalated: bool = False,
    ) -> MessageUsage:
        """Insert canonical usage_ledger row, update quota_buckets, and emit quota.updated."""
        original_currency, original_cost, cost_usd, cost_rub = compute_message_cost(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            fx_usd_rub=self._fx_usd_rub,
        )
        now_iso = utc_now_iso()
        ledger_id = uuid4().hex
        updated_buckets: list[dict[str, Any]] = []

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM quota_buckets WHERE provider_id = ?;",
                (provider_id,),
            )
            buckets = list(await cur.fetchall())
            await cur.close()

            quota_mode = (
                QuotaMode(str(buckets[0]["quota_mode"]))
                if buckets
                else QuotaMode.EXACT_API
            )

            await conn.execute(
                """
                INSERT INTO usage_ledger (
                    id, provider_id, model_id, receipt_id, category_id, quota_mode,
                    prompt_tokens, completion_tokens, reasoning_tokens, media_units,
                    original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                    latency_ms, escalated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    ledger_id,
                    provider_id,
                    model.id,
                    receipt_id,
                    category_id,
                    quota_mode.value,
                    prompt_tokens,
                    completion_tokens,
                    reasoning_tokens,
                    original_currency,
                    original_cost,
                    self._fx_usd_rub,
                    cost_usd,
                    cost_rub,
                    latency_ms,
                    1 if escalated else 0,
                    now_iso,
                ),
            )

            total_tokens = float(prompt_tokens + completion_tokens)
            for b in buckets:
                b_mode = QuotaMode(str(b["quota_mode"]))
                if b_mode == QuotaMode.EXACT_API:
                    new_used = float(b["used_units"] or 0.0) + total_tokens
                    new_spent = float(b["budget_spent"] or 0.0) + original_cost
                elif b_mode == QuotaMode.HEURISTIC_WINDOW:
                    new_used = float(b["used_units"] or 0.0) + 1.0
                    new_spent = float(b["budget_spent"] or 0.0)
                else:
                    new_used = float(b["used_units"] or 0.0) + total_tokens
                    new_spent = float(b["budget_spent"] or 0.0)

                await conn.execute(
                    """
                    UPDATE quota_buckets
                    SET used_units = ?, budget_spent = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (new_used, new_spent, now_iso, b["id"]),
                )
                updated_buckets.append(
                    {
                        "provider_id": provider_id,
                        "model_id": b["model_id"],
                        "quota_mode": b_mode.value,
                        "window_name": str(b["window_name"]),
                        "used_units": new_used,
                        "limit_units": float(b["limit_units"] or 0.0),
                        "budget_spent": new_spent,
                        "reset_at": b["reset_at"],
                    }
                )

            await conn.commit()
        finally:
            await conn.close()

        if self._ws_emit is not None:
            for payload in updated_buckets:
                await self._ws_emit(
                    WsDirection.SERVER_TO_CLIENT,
                    WsEventType.QUOTA_UPDATED,
                    payload,
                )

        return MessageUsage(
            provider_id=provider_id,
            model_id=model.id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            cost_usd=cost_usd,
            cost_rub=cost_rub,
            latency_ms=latency_ms,
        )

    async def calibrate_quota(
        self,
        *,
        provider_id: str,
        window_name: str,
        used_units: float,
        reset_at: str | None = None,
    ) -> QuotaBucketStatus:
        """Manually calibrate a quota bucket (used_units / reset_at)."""
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT * FROM quota_buckets
                WHERE provider_id = ? AND window_name = ?;
                """,
                (provider_id, window_name),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise KeyError(f"Quota bucket {window_name!r} not found for provider {provider_id!r}")

            await conn.execute(
                """
                UPDATE quota_buckets
                SET used_units = ?,
                    reset_at = COALESCE(?, reset_at),
                    calibrated_at = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (used_units, reset_at, now_iso, now_iso, row["id"]),
            )
            await conn.commit()

            cur2 = await conn.execute("SELECT * FROM quota_buckets WHERE id = ?;", (row["id"],))
            updated = await cur2.fetchone()
            await cur2.close()
            assert updated is not None
            bucket = QuotaBucketStatus(
                id=str(updated["id"]),
                window_name=str(updated["window_name"]),
                quota_mode=QuotaMode(str(updated["quota_mode"])),
                window_seconds=int(updated["window_seconds"]),
                limit_units=float(updated["limit_units"]),
                used_units=float(updated["used_units"]),
                budget_currency=updated["budget_currency"],
                budget_limit=float(updated["budget_limit"]),
                budget_spent=float(updated["budget_spent"]),
                reset_at=updated["reset_at"],
                calibrated_at=updated["calibrated_at"],
            )
        finally:
            await conn.close()

        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.QUOTA_UPDATED,
                {
                    "provider_id": provider_id,
                    "model_id": None,
                    "quota_mode": bucket.quota_mode.value,
                    "window_name": bucket.window_name,
                    "used_units": bucket.used_units,
                    "limit_units": bucket.limit_units,
                    "budget_spent": bucket.budget_spent,
                    "reset_at": bucket.reset_at,
                },
            )
        return bucket
