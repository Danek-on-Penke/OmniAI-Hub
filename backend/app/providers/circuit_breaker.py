"""Persistent Circuit Breaker FSM (CLOSED -> OPEN -> HALF_OPEN) backed by SQLite."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CircuitState,
    ProviderHealth,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SecretRedactor

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    normalized = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


class CircuitBreakerService:
    """Manages provider-level Circuit Breaker transitions and cooldown timers."""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
        *,
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._ws_emit = ws_emit

    def set_ws_emitter(self, ws_emit: WsEmitCallback) -> None:
        self._ws_emit = ws_emit

    async def _emit_circuit_changed(
        self,
        *,
        provider_id: str,
        state: CircuitState,
        geo_blocked: bool,
        cooldown_until: str | None,
        reason: str,
    ) -> None:
        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.CIRCUIT_CHANGED,
                {
                    "provider_id": provider_id,
                    "model_id": None,
                    "state": state.value,
                    "geo_blocked": geo_blocked,
                    "cooldown_until": cooldown_until,
                    "reason": self._redactor.redact(reason),
                },
            )

    async def can_execute(self, provider_id: str) -> tuple[bool, CircuitState, str | None]:
        """Check whether requests may proceed; transitions expired OPEN -> HALF_OPEN."""
        now_dt = datetime.now(tz=UTC)
        now_iso = utc_now_iso()
        transitioned_half_open = False

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM circuit_breakers WHERE provider_id = ? AND model_id IS NULL;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return True, CircuitState.CLOSED, None

            state = CircuitState(str(row["state"]))
            geo_blocked = bool(row["geo_blocked"])
            last_code = row["last_error_code"]
            cooldown_until = row["cooldown_until"]

            if state == CircuitState.CLOSED:
                return True, CircuitState.CLOSED, None

            if state == CircuitState.HALF_OPEN:
                return True, CircuitState.HALF_OPEN, None

            # State is OPEN
            if geo_blocked:
                return False, CircuitState.OPEN, "GEO_BLOCKED: manual reset required after fixing proxy"
            if last_code in {"AUTH_401", "AUTH_403"}:
                return False, CircuitState.OPEN, f"Auth error ({last_code}): update secret or reset circuit"

            cooldown_dt = _parse_iso(cooldown_until)
            if cooldown_dt is not None and now_dt >= cooldown_dt:
                await conn.execute(
                    """
                    UPDATE circuit_breakers
                    SET state = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (CircuitState.HALF_OPEN.value, now_iso, row["id"]),
                )
                await conn.commit()
                transitioned_half_open = True
            else:
                reason = str(row["last_error_message"] or f"Circuit OPEN until {cooldown_until}")
                return False, CircuitState.OPEN, reason
        finally:
            await conn.close()

        if transitioned_half_open:
            await self._emit_circuit_changed(
                provider_id=provider_id,
                state=CircuitState.HALF_OPEN,
                geo_blocked=False,
                cooldown_until=None,
                reason="Cooldown elapsed; entering HALF_OPEN probe state",
            )
        return True, CircuitState.HALF_OPEN, None

    async def record_success(self, provider_id: str) -> None:
        """Reset failures and close circuit on successful probe/response."""
        now_iso = utc_now_iso()
        prev_state = CircuitState.CLOSED

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT id, state FROM circuit_breakers WHERE provider_id = ? AND model_id IS NULL;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is not None:
                prev_state = CircuitState(str(row["state"]))
                await conn.execute(
                    """
                    UPDATE circuit_breakers
                    SET state = ?,
                        failure_count = 0,
                        consecutive_successes = consecutive_successes + 1,
                        geo_blocked = 0,
                        last_error_code = NULL,
                        last_error_message = NULL,
                        cooldown_until = NULL,
                        updated_at = ?
                    WHERE id = ?;
                    """,
                    (CircuitState.CLOSED.value, now_iso, row["id"]),
                )
            await conn.execute(
                "UPDATE providers SET health = ?, updated_at = ? WHERE id = ?;",
                (ProviderHealth.HEALTHY.value, now_iso, provider_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        if prev_state != CircuitState.CLOSED:
            await self._emit_circuit_changed(
                provider_id=provider_id,
                state=CircuitState.CLOSED,
                geo_blocked=False,
                cooldown_until=None,
                reason="Probe succeeded; circuit CLOSED",
            )

    async def record_failure(
        self,
        provider_id: str,
        *,
        status_code: int | None,
        error_code: str,
        message: str,
        retry_after_sec: int | None = None,
        geo_blocked: bool = False,
        base_cooldown_sec: int = 60,
        max_cooldown_sec: int = 1800,
    ) -> CircuitState:
        """Update failure counter and open circuit with exponential backoff if tripped."""
        safe_msg = self._redactor.redact(message)
        now_dt = datetime.now(tz=UTC)
        now_iso = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")

        new_state = CircuitState.CLOSED
        cooldown_until: str | None = None
        new_health = ProviderHealth.DEGRADED
        opened_now = False

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM circuit_breakers WHERE provider_id = ? AND model_id IS NULL;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return CircuitState.CLOSED

            prev_state = CircuitState(str(row["state"]))
            failures = int(row["failure_count"]) + 1
            threshold = int(row["failure_threshold"] or 3)

            if geo_blocked:
                new_state = CircuitState.OPEN
                new_health = ProviderHealth.GEO_BLOCKED
                cooldown_until = None
                opened_now = True
            elif status_code in (429, 503) or error_code in {"RATE_LIMIT", "SERVICE_UNAVAILABLE", "QUOTA_EXHAUSTED"}:
                new_state = CircuitState.OPEN
                new_health = ProviderHealth.DEGRADED
                delay = (
                    retry_after_sec
                    if retry_after_sec is not None and retry_after_sec > 0
                    else min(max_cooldown_sec, base_cooldown_sec * (2 ** max(0, failures - 1)))
                )
                cooldown_until = (now_dt + timedelta(seconds=delay)).isoformat(
                    timespec="milliseconds"
                ).replace("+00:00", "Z")
                opened_now = True
            elif status_code in (401, 403):
                new_state = CircuitState.OPEN
                new_health = ProviderHealth.UNAVAILABLE
                error_code = f"AUTH_{status_code}"
                cooldown_until = None
                opened_now = True
            elif prev_state == CircuitState.HALF_OPEN or failures >= threshold:
                new_state = CircuitState.OPEN
                new_health = ProviderHealth.UNAVAILABLE
                exponent = max(0, failures - threshold)
                delay = min(max_cooldown_sec, base_cooldown_sec * (2**exponent))
                cooldown_until = (now_dt + timedelta(seconds=delay)).isoformat(
                    timespec="milliseconds"
                ).replace("+00:00", "Z")
                opened_now = True
            else:
                new_state = CircuitState.CLOSED
                new_health = ProviderHealth.DEGRADED

            await conn.execute(
                """
                UPDATE circuit_breakers
                SET state = ?,
                    failure_count = ?,
                    consecutive_successes = 0,
                    geo_blocked = ?,
                    last_error_code = ?,
                    last_error_message = ?,
                    opened_at = CASE WHEN ? THEN ? ELSE opened_at END,
                    cooldown_until = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    new_state.value,
                    failures,
                    1 if geo_blocked else int(row["geo_blocked"]),
                    error_code,
                    safe_msg,
                    1 if opened_now else 0,
                    now_iso,
                    cooldown_until,
                    now_iso,
                    row["id"],
                ),
            )
            await conn.execute(
                "UPDATE providers SET health = ?, updated_at = ? WHERE id = ?;",
                (new_health.value, now_iso, provider_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        if opened_now:
            await self._audit.log_event(
                event_type="GEO_DRIFT_DETECTED" if geo_blocked else "CIRCUIT_OPENED",
                actor="circuit_breaker",
                severity=AuditSeverity.SECURITY_BLOCK if geo_blocked else AuditSeverity.WARN,
                target_type="provider",
                target_id=provider_id,
                payload={
                    "error_code": error_code,
                    "status_code": status_code,
                    "cooldown_until": cooldown_until,
                    "message": safe_msg,
                },
            )
            await self._emit_circuit_changed(
                provider_id=provider_id,
                state=new_state,
                geo_blocked=geo_blocked,
                cooldown_until=cooldown_until,
                reason=safe_msg,
            )

        return new_state

    async def reset(self, provider_id: str, *, actor: str = "user") -> None:
        """Manually reset a provider's Circuit Breaker to CLOSED."""
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE circuit_breakers
                SET state = ?,
                    failure_count = 0,
                    consecutive_successes = 0,
                    geo_blocked = 0,
                    last_error_code = NULL,
                    last_error_message = NULL,
                    opened_at = NULL,
                    cooldown_until = NULL,
                    updated_at = ?
                WHERE provider_id = ?;
                """,
                (CircuitState.CLOSED.value, now_iso, provider_id),
            )
            await conn.execute(
                "UPDATE providers SET health = ?, updated_at = ? WHERE id = ?;",
                (ProviderHealth.HEALTHY.value, now_iso, provider_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="CIRCUIT_RESET",
            actor=actor,
            severity=AuditSeverity.INFO,
            target_type="provider",
            target_id=provider_id,
            payload={"state": CircuitState.CLOSED.value},
        )
        await self._emit_circuit_changed(
            provider_id=provider_id,
            state=CircuitState.CLOSED,
            geo_blocked=False,
            cooldown_until=None,
            reason="Manual reset by user",
        )
