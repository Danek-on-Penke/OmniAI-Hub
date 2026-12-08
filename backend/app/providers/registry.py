"""Provider registry service for querying status, secrets, health ping, and proxy profiles."""

from __future__ import annotations

import json
from contextlib import suppress
from typing import Any

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CircuitState,
    Contour,
    CostTier,
    PingResult,
    ProviderHealth,
    ProviderModel,
    ProviderStatus,
    ProxyPolicy,
    ProxyProfileStatus,
    QuotaBucketStatus,
    QuotaMode,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SecretVault
from app.providers.base import ProviderAdapter
from app.providers.circuit_breaker import CircuitBreakerService


class ProviderRegistryService:
    """Reads/updates provider statuses, models, keyring secrets, and delegates ping."""

    def __init__(
        self,
        db: DatabaseManager,
        vault: SecretVault,
        redactor: SecretRedactor,
        audit: AuditLogger,
        circuit_breaker: CircuitBreakerService,
        adapters: dict[str, ProviderAdapter],
    ) -> None:
        self._db = db
        self._vault = vault
        self._redactor = redactor
        self._audit = audit
        self._circuit_breaker = circuit_breaker
        self._adapters = adapters

    async def preload_secrets_into_redactor(self) -> None:
        """Register any existing provider/proxy keyring secrets into SecretRedactor on boot."""
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT secret_ref FROM providers WHERE secret_ref IS NOT NULL;")
            for row in await p_cur.fetchall():
                with suppress(Exception):
                    self._vault.get_secret(str(row["secret_ref"]))
            await p_cur.close()

            px_cur = await conn.execute(
                "SELECT credential_ref, pool_nodes_json FROM proxy_profiles;"
            )
            for row in await px_cur.fetchall():
                if row["credential_ref"]:
                    with suppress(Exception):
                        self._vault.get_secret(str(row["credential_ref"]))
                nodes = json.loads(str(row["pool_nodes_json"] or "[]"))
                for node in nodes:
                    ref = node.get("credential_ref") if isinstance(node, dict) else None
                    if ref:
                        with suppress(Exception):
                            self._vault.get_secret(str(ref))
            await px_cur.close()
        finally:
            await conn.close()

    def _safe_has_secret(self, secret_ref: str | None) -> bool:
        if not secret_ref:
            return False
        try:
            return self._vault.has_secret(secret_ref)
        except Exception:
            return False

    async def list_providers(self) -> list[ProviderStatus]:
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT * FROM providers ORDER BY contour, id;")
            provider_rows = list(await p_cur.fetchall())
            await p_cur.close()

            m_cur = await conn.execute("SELECT * FROM models ORDER BY provider_id, cost_tier, id;")
            model_rows = list(await m_cur.fetchall())
            await m_cur.close()

            cb_cur = await conn.execute(
                "SELECT * FROM circuit_breakers WHERE model_id IS NULL;"
            )
            cb_by_provider = {str(r["provider_id"]): dict(r) for r in await cb_cur.fetchall()}
            await cb_cur.close()

            qb_cur = await conn.execute("SELECT * FROM quota_buckets ORDER BY provider_id, id;")
            qb_rows = list(await qb_cur.fetchall())
            await qb_cur.close()
        finally:
            await conn.close()

        models_by_provider: dict[str, list[ProviderModel]] = {}
        for mr in model_rows:
            pid = str(mr["provider_id"])
            models_by_provider.setdefault(pid, []).append(
                ProviderModel(
                    id=str(mr["id"]),
                    provider_id=pid,
                    model_slug=str(mr["model_slug"]),
                    display_name=str(mr["display_name"]),
                    cost_tier=CostTier(str(mr["cost_tier"])),
                    modalities=json.loads(str(mr["modalities_json"])),
                    context_window=int(mr["context_window"]),
                    max_output_tokens=int(mr["max_output_tokens"]),
                    currency=mr["currency"],
                    billing_unit=mr["billing_unit"],
                    input_price=float(mr["input_price"]),
                    output_price=float(mr["output_price"]),
                    unit_price=float(mr["unit_price"]),
                    role_tags=json.loads(str(mr["role_tags_json"])),
                    native_language=dict(mr).get("native_language"),
                    origin_country=dict(mr).get("origin_country"),
                    supported_categories=json.loads(str(mr["supported_categories_json"])),
                    latency_class=mr["latency_class"],
                    enabled=bool(mr["enabled"]),
                )
            )

        quotas_by_provider: dict[str, list[QuotaBucketStatus]] = {}
        for qr in qb_rows:
            pid = str(qr["provider_id"])
            quotas_by_provider.setdefault(pid, []).append(
                QuotaBucketStatus(
                    id=str(qr["id"]),
                    window_name=str(qr["window_name"]),
                    quota_mode=QuotaMode(str(qr["quota_mode"])),
                    window_seconds=int(qr["window_seconds"]),
                    limit_units=float(qr["limit_units"]),
                    used_units=float(qr["used_units"]),
                    budget_currency=qr["budget_currency"],
                    budget_limit=float(qr["budget_limit"]),
                    budget_spent=float(qr["budget_spent"]),
                    reset_at=qr["reset_at"],
                    calibrated_at=qr["calibrated_at"],
                )
            )

        results: list[ProviderStatus] = []
        for pr in provider_rows:
            pid = str(pr["id"])
            cb = cb_by_provider.get(pid, {})
            results.append(
                ProviderStatus(
                    id=pid,
                    display_name=str(pr["display_name"]),
                    contour=Contour(str(pr["contour"])),
                    enabled=bool(pr["enabled"]),
                    proxy_policy=ProxyPolicy(str(pr["proxy_policy"])),
                    proxy_profile_id=pr["proxy_profile_id"],
                    geo_pin_country=pr["geo_pin_country"],
                    origin_country=dict(pr).get("origin_country"),
                    base_url=pr["base_url"],
                    runtime_endpoint=pr["runtime_endpoint"],
                    has_secret=self._safe_has_secret(pr["secret_ref"]),
                    health=ProviderHealth(str(pr["health"])),
                    circuit_state=CircuitState(str(cb.get("state") or CircuitState.CLOSED.value)),
                    cooldown_until=cb.get("cooldown_until"),
                    last_error_code=cb.get("last_error_code"),
                    last_error_message=cb.get("last_error_message"),
                    quotas=quotas_by_provider.get(pid, []),
                    models=models_by_provider.get(pid, []),
                )
            )
        return results

    async def get_provider(self, provider_id: str) -> ProviderStatus | None:
        providers = await self.list_providers()
        for provider in providers:
            if provider.id == provider_id:
                return provider
        return None

    async def set_provider_enabled(self, provider_id: str, enabled: bool) -> ProviderStatus | None:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "UPDATE providers SET enabled = ?, updated_at = ? WHERE id = ?;",
                (1 if enabled else 0, now, provider_id),
            )
            await conn.commit()
            updated_count = cur.rowcount
            await cur.close()
        finally:
            await conn.close()
        if updated_count == 0:
            return None
        return await self.get_provider(provider_id)

    async def set_provider_secret(self, provider_id: str, secret_value: str) -> bool:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return False
            secret_ref = row["secret_ref"] or self._vault.build_ref(f"provider:{provider_id}")
            if not row["secret_ref"]:
                await conn.execute(
                    "UPDATE providers SET secret_ref = ?, updated_at = ? WHERE id = ?;",
                    (secret_ref, utc_now_iso(), provider_id),
                )
                await conn.commit()
        finally:
            await conn.close()

        self._vault.set_secret(str(secret_ref), secret_value)
        await self._audit.log_event(
            event_type="SECRET_UPDATED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="provider",
            target_id=provider_id,
            payload={"action": "set", "secret_ref": str(secret_ref)},
        )

        # If circuit was open due to missing/invalid auth, clear it upon key update.
        provider = await self.get_provider(provider_id)
        if provider and provider.circuit_state == CircuitState.OPEN and (
            provider.last_error_code or ""
        ).startswith("AUTH_"):
            await self._circuit_breaker.reset(provider_id, actor="secret_update")

        return True

    async def delete_provider_secret(self, provider_id: str) -> bool:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return False
            secret_ref = row["secret_ref"] or self._vault.build_ref(f"provider:{provider_id}")
        finally:
            await conn.close()

        deleted = self._vault.delete_secret(str(secret_ref))
        if deleted:
            await self._audit.log_event(
                event_type="SECRET_UPDATED",
                actor="user",
                severity=AuditSeverity.INFO,
                target_type="provider",
                target_id=provider_id,
                payload={"action": "delete", "secret_ref": str(secret_ref)},
            )
        return True

    async def list_proxy_profiles(self) -> list[ProxyProfileStatus]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM proxy_profiles ORDER BY id;")
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        result: list[ProxyProfileStatus] = []
        for row in rows:
            pool_nodes: list[Any] = json.loads(str(row["pool_nodes_json"] or "[]"))
            result.append(
                ProxyProfileStatus(
                    id=str(row["id"]),
                    name=str(row["name"]),
                    proxy_policy=ProxyPolicy(str(row["proxy_policy"])),
                    scheme=row["scheme"],
                    host=row["host"],
                    port=row["port"],
                    expected_country=row["expected_country"],
                    expected_ip_cidr=row["expected_ip_cidr"],
                    geo_check_ttl_sec=int(row["geo_check_ttl_sec"]),
                    last_checked_at=row["last_checked_at"],
                    last_egress_ip=row["last_egress_ip"],
                    last_egress_country=row["last_egress_country"],
                    is_healthy=bool(row["is_healthy"]),
                    has_credential=self._safe_has_secret(row["credential_ref"]),
                    pool_nodes_count=len(pool_nodes),
                )
            )
        return result

    def resolve_adapter(self, provider: ProviderStatus) -> ProviderAdapter | None:
        if provider.id == "mock":
            return self._adapters.get("mock")
        return self._adapters.get(provider.contour.value)

    async def ping_provider(self, provider_id: str) -> PingResult | None:
        provider = await self.get_provider(provider_id)
        if provider is None:
            return None

        adapter = self.resolve_adapter(provider)
        if adapter is None:
            return PingResult(
                provider_id=provider.id,
                ok=False,
                health=ProviderHealth.UNAVAILABLE,
                proxy_policy=provider.proxy_policy,
                latency_ms=0,
                detail=f"Contour {provider.contour.value} is not active in Stage 1 MVP",
            )

        ok, health, latency_ms, detail, egress_country, egress_ip = await adapter.ping(provider=provider)
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                "UPDATE providers SET health = ?, updated_at = ? WHERE id = ?;",
                (health.value, now, provider.id),
            )
            await conn.commit()
        finally:
            await conn.close()

        return PingResult(
            provider_id=provider.id,
            ok=ok,
            health=health,
            proxy_policy=provider.proxy_policy,
            egress_country=egress_country,
            egress_ip=egress_ip,
            latency_ms=latency_ms,
            detail=self._redactor.redact(detail),
        )
