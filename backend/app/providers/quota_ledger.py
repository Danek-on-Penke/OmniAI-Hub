"""Billing ledger (usage_ledger) and quota tracking (quota_buckets)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from app.core.database import DatabaseManager
from app.core.models import (
    CircuitState,
    Contour,
    MessageUsage,
    ProviderHealth,
    ProviderLimitProfile,
    ProviderLimitProfileUpdate,
    ProviderModel,
    ProviderSlidingQuotaStatus,
    QuotaBucketStatus,
    QuotaMode,
    QuotasAnalyticsResponse,
    QuotaWindowUsage,
    TokenConversationBreakdown,
    TokenModelBreakdown,
    TokenProjectBreakdown,
    TokensSummaryResponse,
    WsDirection,
    WsEventType,
    utc_now_iso,
)

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]

_SLIDING_WINDOW_SPECS: list[
    tuple[Literal["5h", "7d", "30d", "rpm", "rpd"], str, Literal["tokens", "requests"], str, int]
] = [
    ("5h", "5ч токены", "tokens", "limit_5h_tokens", 5 * 3600),
    ("7d", "7д токены", "tokens", "limit_7d_tokens", 7 * 86400),
    ("30d", "30д токены", "tokens", "limit_30d_tokens", 30 * 86400),
    ("rpm", "RPM (1м)", "requests", "rpm_limit", 60),
    ("rpd", "RPD (24ч)", "requests", "rpd_requests", 86400),
]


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

            # Check sliding-window quotas (5h / 7d / 30d / rpm / rpd)
            lim_cur = await conn.execute(
                "SELECT * FROM provider_limit_profiles WHERE provider_id = ?;",
                (provider_id,),
            )
            lim_row = await lim_cur.fetchone()
            await lim_cur.close()
            if lim_row is not None:
                limits = {
                    "limit_5h_tokens": int(lim_row["limit_5h_tokens"] or 0),
                    "limit_7d_tokens": int(lim_row["limit_7d_tokens"] or 0),
                    "limit_30d_tokens": int(lim_row["limit_30d_tokens"] or 0),
                    "rpm_limit": int(lim_row["rpm_limit"] or 0),
                    "rpd_requests": int(lim_row["rpd_requests"] or 0),
                }
                if any(v > 0 for v in limits.values()):
                    events = await self._load_provider_recent_events(conn, provider_id, now_dt)
                    windows = self._compute_sliding_windows(limits, events, now_dt)
                    for w in windows:
                        if w.exhausted:
                            return (
                                False,
                                f"Sliding quota {w.label} exhausted for {provider_id} ({w.used}/{w.limit})",
                            )

            return True, None
        finally:
            await conn.close()

    @staticmethod
    def _compute_sliding_windows(
        limits: dict[str, int],
        events: list[tuple[datetime, int]],
        now_dt: datetime,
    ) -> list[QuotaWindowUsage]:
        """Compute exact sliding-window token/request counters, remaining budget, and reset ETA."""
        results: list[QuotaWindowUsage] = []
        for key, label, unit, col_name, window_sec in _SLIDING_WINDOW_SPECS:
            limit = max(0, int(limits.get(col_name, 0) or 0))
            cutoff = now_dt - timedelta(seconds=window_sec)
            in_win = [(ts, tok) for ts, tok in events if ts >= cutoff]
            used = (
                sum(tok for _, tok in in_win)
                if unit == "tokens"
                else len(in_win)
            )
            if limit <= 0:
                results.append(
                    QuotaWindowUsage(
                        window_key=key,
                        label=label,
                        unit=unit,
                        used=used,
                        limit=0,
                        remaining=None,
                        pct_remaining=None,
                        exhausted=False,
                        reset_at=None,
                        seconds_until_reset=None,
                    )
                )
                continue

            remaining = max(0, limit - used)
            pct_remaining = round(max(0.0, min(100.0, (remaining / limit) * 100.0)), 1)
            exhausted = used >= limit
            reset_at: str | None = None
            seconds_until_reset: int | None = None

            if in_win and used > 0:
                unlock_dt = in_win[0][0] + timedelta(seconds=window_sec)
                if exhausted:
                    freed = 0
                    for ts, tok in in_win:
                        freed += tok if unit == "tokens" else 1
                        unlock_dt = ts + timedelta(seconds=window_sec)
                        if (used - freed) < limit:
                            break
                seconds_until_reset = max(0, int((unlock_dt - now_dt).total_seconds()))
                reset_at = (
                    unlock_dt.astimezone(UTC)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z")
                )

            results.append(
                QuotaWindowUsage(
                    window_key=key,
                    label=label,
                    unit=unit,
                    used=used,
                    limit=limit,
                    remaining=remaining,
                    pct_remaining=pct_remaining,
                    exhausted=exhausted,
                    reset_at=reset_at,
                    seconds_until_reset=seconds_until_reset,
                )
            )
        return results

    @staticmethod
    async def _load_provider_recent_events(
        conn: Any,
        provider_id: str,
        now_dt: datetime,
    ) -> list[tuple[datetime, int]]:
        cutoff_iso = (
            (now_dt - timedelta(days=31))
            .astimezone(UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        cur = await conn.execute(
            """
            SELECT created_at, prompt_tokens, completion_tokens, reasoning_tokens, total_tokens
            FROM usage_ledger
            WHERE provider_id = ? AND created_at >= ?
            ORDER BY created_at ASC;
            """,
            (provider_id, cutoff_iso),
        )
        rows = await cur.fetchall()
        await cur.close()
        events: list[tuple[datetime, int]] = []
        for r in rows:
            dt_val = _parse_iso(str(r["created_at"]))
            if dt_val is None:
                continue
            dt_utc = dt_val.astimezone(UTC) if dt_val.tzinfo else dt_val.replace(tzinfo=UTC)
            tok = int(r["total_tokens"] or 0)
            if tok <= 0:
                tok = int(r["prompt_tokens"] or 0) + int(r["completion_tokens"] or 0) + int(
                    r["reasoning_tokens"] or 0
                )
            events.append((dt_utc, max(0, tok)))
        events.sort(key=lambda item: item[0])
        return events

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
        conversation_id: str | None = None,
        conversation_title: str | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
    ) -> MessageUsage:
        """Insert canonical usage_ledger row with deletion-immune snapshots and update quotas."""
        original_currency, original_cost, cost_usd, cost_rub = compute_message_cost(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            fx_usd_rub=self._fx_usd_rub,
        )
        now_iso = utc_now_iso()
        ledger_id = uuid4().hex
        updated_buckets: list[dict[str, Any]] = []
        total_tokens_int = (
            max(0, int(prompt_tokens))
            + max(0, int(completion_tokens))
            + max(0, int(reasoning_tokens))
        )

        conn = await self._db.open_connection()
        try:
            eff_conv_id = conversation_id
            eff_conv_title = conversation_title
            eff_proj_id = project_id
            eff_proj_name = project_name

            if eff_conv_id is None and receipt_id is not None:
                r_cur = await conn.execute(
                    "SELECT conversation_id FROM routing_receipts WHERE id = ?;",
                    (receipt_id,),
                )
                r_row = await r_cur.fetchone()
                await r_cur.close()
                if r_row is not None and r_row["conversation_id"]:
                    eff_conv_id = str(r_row["conversation_id"])

            if eff_conv_id is not None and (eff_conv_title is None or eff_proj_id is None):
                c_cur = await conn.execute(
                    """
                    SELECT c.title, c.project_id, p.name AS project_name
                    FROM conversations c
                    LEFT JOIN projects p ON p.id = c.project_id
                    WHERE c.id = ?;
                    """,
                    (eff_conv_id,),
                )
                c_row = await c_cur.fetchone()
                await c_cur.close()
                if c_row is not None:
                    if eff_conv_title is None:
                        eff_conv_title = str(c_row["title"] or "")
                    if eff_proj_id is None and c_row["project_id"]:
                        eff_proj_id = str(c_row["project_id"])
                    if eff_proj_name is None and c_row["project_name"]:
                        eff_proj_name = str(c_row["project_name"])

            if eff_proj_id is not None and eff_proj_name is None:
                p_cur = await conn.execute(
                    "SELECT name FROM projects WHERE id = ?;",
                    (eff_proj_id,),
                )
                p_row = await p_cur.fetchone()
                await p_cur.close()
                if p_row is not None:
                    eff_proj_name = str(p_row["name"] or "")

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
                    id, provider_id, model_id, receipt_id, conversation_id,
                    conversation_title_snapshot, project_id, project_name_snapshot,
                    category_id, quota_mode, prompt_tokens, completion_tokens,
                    reasoning_tokens, total_tokens, media_units,
                    original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                    latency_ms, escalated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    ledger_id,
                    provider_id,
                    model.id,
                    receipt_id,
                    eff_conv_id,
                    eff_conv_title or "",
                    eff_proj_id,
                    eff_proj_name or "",
                    category_id,
                    quota_mode.value,
                    prompt_tokens,
                    completion_tokens,
                    reasoning_tokens,
                    total_tokens_int,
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

    async def get_tokens_summary(self) -> TokensSummaryResponse:
        """Aggregate indestructible lifetime, per-chat (incl. deleted), per-project, and per-model tokens."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT
                    u.provider_id,
                    u.model_id,
                    COALESCE(u.conversation_id, rr.conversation_id) AS eff_conv_id,
                    u.conversation_title_snapshot,
                    COALESCE(c.project_id, u.project_id) AS eff_proj_id,
                    u.project_name_snapshot,
                    u.prompt_tokens,
                    u.completion_tokens,
                    u.reasoning_tokens,
                    u.total_tokens,
                    u.cost_usd,
                    u.cost_rub,
                    u.created_at,
                    c.id AS live_conv_id,
                    c.title AS live_conv_title,
                    p.id AS live_proj_id,
                    p.name AS live_proj_name,
                    COALESCE(m.cost_tier, 'cheap_api') AS model_cost_tier
                FROM usage_ledger u
                LEFT JOIN routing_receipts rr ON rr.id = u.receipt_id
                LEFT JOIN conversations c ON c.id = COALESCE(u.conversation_id, rr.conversation_id)
                LEFT JOIN projects p ON p.id = COALESCE(c.project_id, u.project_id)
                LEFT JOIN models m ON m.id = u.model_id
                ORDER BY u.created_at DESC;
                """
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        lt_req = 0
        lt_prompt = 0
        lt_comp = 0
        lt_reason = 0
        lt_total = 0
        lt_usd = 0.0
        lt_rub = 0.0

        conv_map: dict[str, dict[str, Any]] = {}
        proj_map: dict[str, dict[str, Any]] = {}
        model_map: dict[str, dict[str, Any]] = {}

        for r in rows:
            p_tok = max(0, int(r["prompt_tokens"] or 0))
            c_tok = max(0, int(r["completion_tokens"] or 0))
            r_tok = max(0, int(r["reasoning_tokens"] or 0))
            t_tok = max(0, int(r["total_tokens"] or 0))
            if t_tok == 0 and (p_tok + c_tok + r_tok) > 0:
                t_tok = p_tok + c_tok + r_tok
            c_usd = float(r["cost_usd"] or 0.0)
            c_rub = float(r["cost_rub"] or 0.0)
            created_at = str(r["created_at"] or "")

            lt_req += 1
            lt_prompt += p_tok
            lt_comp += c_tok
            lt_reason += r_tok
            lt_total += t_tok
            lt_usd += c_usd
            lt_rub += c_rub

            eff_conv_id = str(r["eff_conv_id"]) if r["eff_conv_id"] else None
            eff_proj_id = str(r["eff_proj_id"]) if r["eff_proj_id"] else None
            live_proj_name = str(r["live_proj_name"]) if r["live_proj_name"] else None
            snap_proj_name = str(r["project_name_snapshot"] or "")

            if eff_conv_id is not None:
                is_conv_deleted = r["live_conv_id"] is None
                title = (
                    str(r["live_conv_title"])
                    if r["live_conv_title"]
                    else (str(r["conversation_title_snapshot"] or "") or "Удалённый диалог")
                )
                proj_label = live_proj_name or (snap_proj_name or None)
                cb = conv_map.setdefault(
                    eff_conv_id,
                    {
                        "conversation_id": eff_conv_id,
                        "title": title,
                        "project_id": eff_proj_id,
                        "project_name": proj_label,
                        "is_deleted": is_conv_deleted,
                        "requests": 0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                        "cost_usd": 0.0,
                        "cost_rub": 0.0,
                        "last_used_at": created_at,
                    },
                )
                cb["requests"] += 1
                cb["prompt_tokens"] += p_tok
                cb["completion_tokens"] += c_tok
                cb["reasoning_tokens"] += r_tok
                cb["total_tokens"] += t_tok
                cb["cost_usd"] += c_usd
                cb["cost_rub"] += c_rub
                if created_at > str(cb["last_used_at"] or ""):
                    cb["last_used_at"] = created_at

            proj_key = eff_proj_id or "__no_project__"
            is_proj_deleted = bool(eff_proj_id is not None and r["live_proj_id"] is None)
            proj_name = (
                live_proj_name
                or snap_proj_name
                or ("Удалённый проект" if eff_proj_id else "Без проекта")
            )
            pb = proj_map.setdefault(
                proj_key,
                {
                    "project_id": eff_proj_id,
                    "project_name": proj_name,
                    "is_deleted": is_proj_deleted,
                    "requests": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_rub": 0.0,
                },
            )
            pb["requests"] += 1
            pb["prompt_tokens"] += p_tok
            pb["completion_tokens"] += c_tok
            pb["reasoning_tokens"] += r_tok
            pb["total_tokens"] += t_tok
            pb["cost_usd"] += c_usd
            pb["cost_rub"] += c_rub

            provider_id = str(r["provider_id"])
            model_id = str(r["model_id"])
            cost_tier = str(r["model_cost_tier"] or "cheap_api")
            mb = model_map.setdefault(
                f"{provider_id}::{model_id}",
                {
                    "provider_id": provider_id,
                    "model_id": model_id,
                    "cost_tier": cost_tier,
                    "requests": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_rub": 0.0,
                },
            )
            mb["requests"] += 1
            mb["prompt_tokens"] += p_tok
            mb["completion_tokens"] += c_tok
            mb["reasoning_tokens"] += r_tok
            mb["total_tokens"] += t_tok
            mb["cost_usd"] += c_usd
            mb["cost_rub"] += c_rub

        by_conversation = [
            TokenConversationBreakdown(
                conversation_id=v["conversation_id"],
                title=v["title"],
                project_id=v["project_id"],
                project_name=v["project_name"],
                is_deleted=bool(v["is_deleted"]),
                requests=int(v["requests"]),
                prompt_tokens=int(v["prompt_tokens"]),
                completion_tokens=int(v["completion_tokens"]),
                reasoning_tokens=int(v["reasoning_tokens"]),
                total_tokens=int(v["total_tokens"]),
                cost_usd=round(float(v["cost_usd"]), 6),
                cost_rub=round(float(v["cost_rub"]), 4),
                last_used_at=v["last_used_at"] or None,
            )
            for v in sorted(conv_map.values(), key=lambda x: (-int(x["total_tokens"]), str(x["last_used_at"])))
        ]

        by_project = [
            TokenProjectBreakdown(
                project_id=v["project_id"],
                project_name=v["project_name"],
                is_deleted=bool(v["is_deleted"]),
                requests=int(v["requests"]),
                prompt_tokens=int(v["prompt_tokens"]),
                completion_tokens=int(v["completion_tokens"]),
                reasoning_tokens=int(v["reasoning_tokens"]),
                total_tokens=int(v["total_tokens"]),
                cost_usd=round(float(v["cost_usd"]), 6),
                cost_rub=round(float(v["cost_rub"]), 4),
            )
            for v in sorted(proj_map.values(), key=lambda x: -int(x["total_tokens"]))
        ]

        by_model = [
            TokenModelBreakdown(
                provider_id=v["provider_id"],
                model_id=v["model_id"],
                cost_tier=v["cost_tier"],
                requests=int(v["requests"]),
                prompt_tokens=int(v["prompt_tokens"]),
                completion_tokens=int(v["completion_tokens"]),
                reasoning_tokens=int(v["reasoning_tokens"]),
                total_tokens=int(v["total_tokens"]),
                cost_usd=round(float(v["cost_usd"]), 6),
                cost_rub=round(float(v["cost_rub"]), 4),
            )
            for v in sorted(model_map.values(), key=lambda x: -int(x["total_tokens"]))
        ]

        deleted_tokens = sum(c.total_tokens for c in by_conversation if c.is_deleted)
        deleted_count = sum(1 for c in by_conversation if c.is_deleted)

        return TokensSummaryResponse(
            lifetime_requests=lt_req,
            lifetime_prompt_tokens=lt_prompt,
            lifetime_completion_tokens=lt_comp,
            lifetime_reasoning_tokens=lt_reason,
            lifetime_total_tokens=lt_total,
            lifetime_cost_usd=round(lt_usd, 6),
            lifetime_cost_rub=round(lt_rub, 4),
            deleted_conversations_tokens=deleted_tokens,
            deleted_conversations_count=deleted_count,
            fx_usd_rub=self._fx_usd_rub,
            by_conversation=by_conversation,
            by_project=by_project,
            by_model=by_model,
        )

    async def update_provider_limits(
        self,
        provider_id: str,
        body: ProviderLimitProfileUpdate,
    ) -> ProviderLimitProfile | None:
        """Create or update manual sliding-window limit profile for a provider."""
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT id FROM providers WHERE id = ?;", (provider_id,))
            p_row = await p_cur.fetchone()
            await p_cur.close()
            if p_row is None:
                return None

            await conn.execute(
                """
                INSERT INTO provider_limit_profiles (
                    provider_id, limit_5h_tokens, limit_7d_tokens, limit_30d_tokens,
                    rpm_limit, rpd_requests, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    limit_5h_tokens = excluded.limit_5h_tokens,
                    limit_7d_tokens = excluded.limit_7d_tokens,
                    limit_30d_tokens = excluded.limit_30d_tokens,
                    rpm_limit = excluded.rpm_limit,
                    rpd_requests = excluded.rpd_requests,
                    updated_at = excluded.updated_at;
                """,
                (
                    provider_id,
                    body.limit_5h_tokens,
                    body.limit_7d_tokens,
                    body.limit_30d_tokens,
                    body.rpm_limit,
                    body.rpd_requests,
                    now_iso,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        return ProviderLimitProfile(
            provider_id=provider_id,
            limit_5h_tokens=body.limit_5h_tokens,
            limit_7d_tokens=body.limit_7d_tokens,
            limit_30d_tokens=body.limit_30d_tokens,
            rpm_limit=body.rpm_limit,
            rpd_requests=body.rpd_requests,
            updated_at=now_iso,
        )

    async def get_quotas_analytics(self) -> QuotasAnalyticsResponse:
        """Compute live 5h/7d/30d + rpm/rpd sliding-window usage and reset ETA for all providers."""
        now_dt = datetime.now(tz=UTC)
        now_iso = utc_now_iso()
        cutoff_31d = (
            (now_dt - timedelta(days=31))
            .astimezone(UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )

        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT * FROM providers ORDER BY enabled DESC, contour, id;")
            provider_rows = list(await p_cur.fetchall())
            await p_cur.close()

            cb_cur = await conn.execute("SELECT * FROM circuit_breakers WHERE model_id IS NULL;")
            cb_by_provider = {str(r["provider_id"]): dict(r) for r in await cb_cur.fetchall()}
            await cb_cur.close()

            lim_cur = await conn.execute("SELECT * FROM provider_limit_profiles;")
            limits_by_provider = {str(r["provider_id"]): dict(r) for r in await lim_cur.fetchall()}
            await lim_cur.close()

            ev_cur = await conn.execute(
                """
                SELECT provider_id, created_at, prompt_tokens, completion_tokens,
                       reasoning_tokens, total_tokens
                FROM usage_ledger
                WHERE created_at >= ?
                ORDER BY created_at ASC;
                """,
                (cutoff_31d,),
            )
            ev_rows = list(await ev_cur.fetchall())
            await ev_cur.close()
        finally:
            await conn.close()

        events_by_provider: dict[str, list[tuple[datetime, int]]] = {}
        for er in ev_rows:
            pid = str(er["provider_id"])
            dt_val = _parse_iso(str(er["created_at"]))
            if dt_val is None:
                continue
            dt_utc = dt_val.astimezone(UTC) if dt_val.tzinfo else dt_val.replace(tzinfo=UTC)
            tok = int(er["total_tokens"] or 0)
            if tok <= 0:
                tok = int(er["prompt_tokens"] or 0) + int(er["completion_tokens"] or 0) + int(
                    er["reasoning_tokens"] or 0
                )
            events_by_provider.setdefault(pid, []).append((dt_utc, max(0, tok)))

        statuses: list[ProviderSlidingQuotaStatus] = []
        for pr in provider_rows:
            pid = str(pr["id"])
            cb = cb_by_provider.get(pid, {})
            lim_raw = limits_by_provider.get(pid, {})
            limits_dict = {
                "limit_5h_tokens": int(lim_raw.get("limit_5h_tokens") or 0),
                "limit_7d_tokens": int(lim_raw.get("limit_7d_tokens") or 0),
                "limit_30d_tokens": int(lim_raw.get("limit_30d_tokens") or 0),
                "rpm_limit": int(lim_raw.get("rpm_limit") or 0),
                "rpd_requests": int(lim_raw.get("rpd_requests") or 0),
            }
            events = sorted(events_by_provider.get(pid, []), key=lambda item: item[0])
            windows = self._compute_sliding_windows(limits_dict, events, now_dt)
            capped_pcts = [w.pct_remaining for w in windows if w.pct_remaining is not None]
            statuses.append(
                ProviderSlidingQuotaStatus(
                    provider_id=pid,
                    display_name=str(pr["display_name"]),
                    contour=Contour(str(pr["contour"])),
                    enabled=bool(pr["enabled"]),
                    health=ProviderHealth(str(pr["health"])),
                    circuit_state=CircuitState(str(cb.get("state") or CircuitState.CLOSED.value)),
                    cooldown_until=cb.get("cooldown_until"),
                    limits=ProviderLimitProfile(
                        provider_id=pid,
                        limit_5h_tokens=limits_dict["limit_5h_tokens"],
                        limit_7d_tokens=limits_dict["limit_7d_tokens"],
                        limit_30d_tokens=limits_dict["limit_30d_tokens"],
                        rpm_limit=limits_dict["rpm_limit"],
                        rpd_requests=limits_dict["rpd_requests"],
                        updated_at=lim_raw.get("updated_at"),
                    ),
                    windows=windows,
                    any_exhausted=any(w.exhausted for w in windows),
                    min_pct_remaining=min(capped_pcts) if capped_pcts else None,
                )
            )

        return QuotasAnalyticsResponse(generated_at=now_iso, providers=statuses)
