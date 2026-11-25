"""Geo-Drift Protection for STATIC_PINNED_PROXY and proxy profile health checks."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CircuitState,
    ProviderHealth,
    ProxyPolicy,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.network.proxy_router import ProxyConfigError, ProxyRouter

logger = logging.getLogger("omniai.network.geo_drift")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]


class GeoCheckResult(BaseModel):
    proxy_profile_id: str
    expected_country: str | None = None
    actual_country: str | None = None
    actual_ip: str | None = None
    is_healthy: bool
    detail: str = ""


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    normalized = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


class GeoDriftChecker:
    """Verifies egress country / CIDR through the target proxy before allowing requests."""

    def __init__(
        self,
        db: DatabaseManager,
        proxy_router: ProxyRouter,
        audit: AuditLogger,
        *,
        geo_check_endpoint: str = "https://ipinfo.io/json",
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._db = db
        self._proxy_router = proxy_router
        self._audit = audit
        self._geo_check_endpoint = geo_check_endpoint
        self._ws_emit = ws_emit

    def set_ws_emitter(self, ws_emit: WsEmitCallback) -> None:
        self._ws_emit = ws_emit

    async def _mark_geo_blocked(
        self,
        *,
        profile_id: str,
        reason: str,
        expected_country: str | None,
        actual_country: str | None,
        actual_ip: str | None,
    ) -> None:
        now = utc_now_iso()
        affected_providers: list[str] = []

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE proxy_profiles
                SET is_healthy = 0,
                    last_checked_at = ?,
                    last_egress_ip = ?,
                    last_egress_country = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (now, actual_ip, actual_country, now, profile_id),
            )
            cur = await conn.execute(
                """
                SELECT id FROM providers
                WHERE proxy_profile_id = ? AND proxy_policy = ?;
                """,
                (profile_id, ProxyPolicy.STATIC_PINNED_PROXY.value),
            )
            rows = list(await cur.fetchall())
            await cur.close()

            for row in rows:
                pid = str(row["id"])
                affected_providers.append(pid)
                await conn.execute(
                    "UPDATE providers SET health = ?, updated_at = ? WHERE id = ?;",
                    (ProviderHealth.GEO_BLOCKED.value, now, pid),
                )
                await conn.execute(
                    """
                    UPDATE circuit_breakers
                    SET state = ?,
                        geo_blocked = 1,
                        last_error_code = 'GEO_BLOCKED',
                        last_error_message = ?,
                        opened_at = ?,
                        cooldown_until = NULL,
                        updated_at = ?
                    WHERE provider_id = ?;
                    """,
                    (CircuitState.OPEN.value, reason, now, now, pid),
                )

            await conn.commit()
        finally:
            await conn.close()

        for pid in affected_providers:
            await self._audit.log_event(
                event_type="GEO_DRIFT_DETECTED",
                actor="geo_drift_checker",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="provider",
                target_id=pid,
                payload={
                    "proxy_profile_id": profile_id,
                    "expected_country": expected_country,
                    "actual_country": actual_country,
                    "actual_ip": actual_ip,
                    "reason": reason,
                },
            )
            if self._ws_emit is not None:
                await self._ws_emit(
                    WsDirection.SERVER_TO_CLIENT,
                    WsEventType.CIRCUIT_CHANGED,
                    {
                        "provider_id": pid,
                        "model_id": None,
                        "state": CircuitState.OPEN.value,
                        "geo_blocked": True,
                        "cooldown_until": None,
                        "reason": reason,
                    },
                )

    async def check_profile(
        self,
        proxy_profile_id: str,
        *,
        force: bool = False,
    ) -> GeoCheckResult:
        """Check egress IP and country for a proxy profile, respecting TTL unless force=True."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM proxy_profiles WHERE id = ?;",
                (proxy_profile_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise ProxyConfigError(f"Unknown proxy profile {proxy_profile_id!r}")
            profile = dict(row)
        finally:
            await conn.close()

        policy = ProxyPolicy(str(profile["proxy_policy"]))
        expected_country: str | None = profile.get("expected_country")
        expected_cidr: str | None = profile.get("expected_ip_cidr")

        if policy == ProxyPolicy.DIRECT:
            now = utc_now_iso()
            conn = await self._db.open_connection()
            try:
                await conn.execute(
                    "UPDATE proxy_profiles SET is_healthy = 1, last_checked_at = ?, updated_at = ? WHERE id = ?;",
                    (now, now, proxy_profile_id),
                )
                await conn.commit()
            finally:
                await conn.close()
            return GeoCheckResult(
                proxy_profile_id=proxy_profile_id,
                expected_country=None,
                actual_country=None,
                actual_ip=None,
                is_healthy=True,
                detail="DIRECT connection",
            )

        # Respect cached healthy check within geo_check_ttl_sec when not forced.
        ttl_sec = int(profile.get("geo_check_ttl_sec") or 300)
        last_checked = _parse_iso(profile.get("last_checked_at"))
        if (
            not force
            and bool(profile.get("is_healthy"))
            and last_checked is not None
            and (datetime.now(tz=UTC) - last_checked).total_seconds() < ttl_sec
        ):
            return GeoCheckResult(
                proxy_profile_id=proxy_profile_id,
                expected_country=expected_country,
                actual_country=profile.get("last_egress_country"),
                actual_ip=profile.get("last_egress_ip"),
                is_healthy=True,
                detail="Cached within TTL",
            )

        actual_ip: str | None = None
        actual_country: str | None = None
        failure_reason: str | None = None

        built = await self._proxy_router.get_profile_client(proxy_profile_id, timeout_sec=10.0)
        try:
            response = await built.client.get(self._geo_check_endpoint)
            if response.status_code >= 400:
                failure_reason = f"Geo endpoint returned HTTP {response.status_code}"
            else:
                payload = response.json()
                raw_ip = payload.get("ip") or payload.get("query")
                raw_country = payload.get("country") or payload.get("country_code") or payload.get("countryCode")
                actual_ip = str(raw_ip).strip() if raw_ip else None
                actual_country = str(raw_country).strip().upper() if raw_country else None
        except Exception as exc:
            failure_reason = f"Geo probe error: {type(exc).__name__}: {exc}"
        finally:
            await built.client.aclose()

        if (
            failure_reason is None
            and expected_country
            and (not actual_country or actual_country != expected_country.upper())
        ):
            failure_reason = (
                f"Geo-Drift mismatch: expected {expected_country.upper()}, "
                f"got {actual_country or 'UNKNOWN'}"
            )

        if failure_reason is None and expected_cidr and actual_ip:
            try:
                ip_obj = ipaddress.ip_address(actual_ip)
                net_obj = ipaddress.ip_network(expected_cidr, strict=False)
                if ip_obj not in net_obj:
                    failure_reason = f"IP {actual_ip} outside expected CIDR {expected_cidr}"
            except ValueError as exc:
                failure_reason = f"Invalid IP/CIDR check: {exc}"

        if failure_reason is not None:
            logger.warning(
                "Geo-Drift check failed for %s: %s",
                proxy_profile_id,
                failure_reason,
                extra={"event": "geo_drift_failed"},
            )
            if policy == ProxyPolicy.STATIC_PINNED_PROXY:
                await self._mark_geo_blocked(
                    profile_id=proxy_profile_id,
                    reason=failure_reason,
                    expected_country=expected_country,
                    actual_country=actual_country,
                    actual_ip=actual_ip,
                )
            else:
                now = utc_now_iso()
                conn = await self._db.open_connection()
                try:
                    await conn.execute(
                        """
                        UPDATE proxy_profiles
                        SET is_healthy = 0, last_checked_at = ?, last_egress_ip = ?,
                            last_egress_country = ?, updated_at = ?
                        WHERE id = ?;
                        """,
                        (now, actual_ip, actual_country, now, proxy_profile_id),
                    )
                    await conn.commit()
                finally:
                    await conn.close()
            return GeoCheckResult(
                proxy_profile_id=proxy_profile_id,
                expected_country=expected_country,
                actual_country=actual_country,
                actual_ip=actual_ip,
                is_healthy=False,
                detail=failure_reason,
            )

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE proxy_profiles
                SET is_healthy = 1, last_checked_at = ?, last_egress_ip = ?,
                    last_egress_country = ?, updated_at = ?
                WHERE id = ?;
                """,
                (now, actual_ip, actual_country, now, proxy_profile_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        return GeoCheckResult(
            proxy_profile_id=proxy_profile_id,
            expected_country=expected_country,
            actual_country=actual_country,
            actual_ip=actual_ip,
            is_healthy=True,
            detail="OK",
        )

    async def check_all_profiles(
        self,
        *,
        proxy_profile_id: str | None = None,
        force: bool = True,
    ) -> list[GeoCheckResult]:
        if proxy_profile_id is not None:
            return [await self.check_profile(proxy_profile_id, force=force)]

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT id FROM proxy_profiles ORDER BY id;")
            ids = [str(r["id"]) for r in await cur.fetchall()]
            await cur.close()
        finally:
            await conn.close()

        results: list[GeoCheckResult] = []
        for pid in ids:
            results.append(await self.check_profile(pid, force=force))
        return results

    async def ensure_provider_geo_ok(self, provider_id: str) -> GeoCheckResult | None:
        """Mandatory pre-flight check for STATIC_PINNED_PROXY providers before sending requests."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT proxy_policy, proxy_profile_id FROM providers WHERE id = ?;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None:
            return None
        if str(row["proxy_policy"]) != ProxyPolicy.STATIC_PINNED_PROXY.value:
            return None
        profile_id = row["proxy_profile_id"]
        if not profile_id:
            return GeoCheckResult(
                proxy_profile_id="<missing>",
                is_healthy=False,
                detail="STATIC_PINNED_PROXY provider has no proxy_profile_id",
            )
        return await self.check_profile(str(profile_id), force=False)
