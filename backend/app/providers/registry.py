"""Provider registry service for querying status, secrets, health ping, and proxy profiles."""

from __future__ import annotations

import json
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, cast

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CircuitState,
    Contour,
    CostTier,
    DiscoveredModelTier,
    PingResult,
    ProviderHealth,
    ProviderKeySlotStatus,
    ProviderKeysStatusResponse,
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

    def register_adapter(self, key: str, adapter: ProviderAdapter) -> None:
        self._adapters[key] = adapter

    async def preload_secrets_into_redactor(self) -> None:
        """Register any existing provider/proxy keyring secrets into SecretRedactor on boot."""
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT secret_ref FROM providers WHERE secret_ref IS NOT NULL;")
            for row in await p_cur.fetchall():
                with suppress(Exception):
                    self._vault.get_secret(str(row["secret_ref"]))
            await p_cur.close()

            kp_cur = await conn.execute("SELECT secret_ref FROM provider_key_pool;")
            for row in await kp_cur.fetchall():
                with suppress(Exception):
                    self._vault.get_secret(str(row["secret_ref"]))
            await kp_cur.close()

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
        now_dt = datetime.now(tz=UTC)
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT * FROM providers ORDER BY contour, id;")
            provider_rows = list(await p_cur.fetchall())
            await p_cur.close()

            m_cur = await conn.execute("SELECT * FROM models ORDER BY provider_id, cost_tier, id;")
            model_rows = list(await m_cur.fetchall())
            await m_cur.close()

            dm_cur = await conn.execute("SELECT * FROM discovered_models;")
            dm_by_id = {str(r["id"]): dict(r) for r in await dm_cur.fetchall()}
            await dm_cur.close()

            cb_cur = await conn.execute(
                "SELECT * FROM circuit_breakers WHERE model_id IS NULL;"
            )
            cb_by_provider = {str(r["provider_id"]): dict(r) for r in await cb_cur.fetchall()}
            await cb_cur.close()

            qb_cur = await conn.execute("SELECT * FROM quota_buckets ORDER BY provider_id, id;")
            qb_rows = list(await qb_cur.fetchall())
            await qb_cur.close()

            kp_cur = await conn.execute(
                "SELECT * FROM provider_key_pool ORDER BY provider_id, slot_index ASC;"
            )
            kp_rows = list(await kp_cur.fetchall())
            await kp_cur.close()

            dirty_kp = False
            kp_by_provider: dict[str, list[ProviderKeySlotStatus]] = {}
            for kr in kp_rows:
                pid = str(kr["provider_id"])
                sref = str(kr["secret_ref"])
                if not self._safe_has_secret(sref):
                    continue
                st = CircuitState(str(kr["state"]))
                cd_until = kr["cooldown_until"]
                err_code = kr["last_error_code"]
                if st == CircuitState.OPEN and err_code not in {"AUTH_401", "AUTH_403"} and cd_until:
                    try:
                        norm_cd = str(cd_until)[:-1] + "+00:00" if str(cd_until).endswith("Z") else str(cd_until)
                        if now_dt >= datetime.fromisoformat(norm_cd):
                            st = CircuitState.HALF_OPEN
                            cd_until = None
                            await conn.execute(
                                "UPDATE provider_key_pool SET state = ?, cooldown_until = NULL, updated_at = ? WHERE id = ?;",
                                (CircuitState.HALF_OPEN.value, now_iso, kr["id"]),
                            )
                            dirty_kp = True
                    except ValueError:
                        pass
                kp_by_provider.setdefault(pid, []).append(
                    ProviderKeySlotStatus(
                        key_slot=str(kr["key_slot"]),
                        slot_index=int(kr["slot_index"]),
                        state=st,
                        is_active=(st != CircuitState.OPEN),
                        cooldown_until=cd_until,
                        last_error_code=err_code,
                        failure_count=int(kr["failure_count"] or 0),
                        last_used_at=kr["last_used_at"],
                    )
                )
            if dirty_kp:
                await conn.commit()
        finally:
            await conn.close()

        models_by_provider: dict[str, list[ProviderModel]] = {}
        for mr in model_rows:
            pid = str(mr["provider_id"])
            mid = str(mr["id"])
            dm = dm_by_id.get(mid)
            cost_tier = CostTier(str(mr["cost_tier"]))
            modalities = json.loads(str(mr["modalities_json"]))
            default_free = (
                cost_tier == CostTier.LOCAL_FREE
                or ":free" in str(mr["model_slug"]).lower()
                or (
                    str(mr["currency"]) == "NONE"
                    and float(mr["input_price"]) == 0.0
                    and float(mr["output_price"]) == 0.0
                )
            )
            raw_tier = str(dm["tier"]) if dm is not None else (
                "local_free"
                if default_free
                else ("flagship_api" if cost_tier == CostTier.FLAGSHIP_API else "cheap_api")
            )
            eff_tier = cast(
                "DiscoveredModelTier",
                raw_tier if raw_tier in {"local_free", "cheap_api", "balanced", "flagship_api"} else "cheap_api",
            )
            models_by_provider.setdefault(pid, []).append(
                ProviderModel(
                    id=mid,
                    provider_id=pid,
                    model_slug=str(mr["model_slug"]),
                    display_name=str(mr["display_name"]),
                    cost_tier=cost_tier,
                    modalities=modalities,
                    context_window=int(dm["context_length"]) if dm is not None else int(mr["context_window"]),
                    max_output_tokens=int(mr["max_output_tokens"]),
                    currency=mr["currency"],
                    billing_unit=mr["billing_unit"],
                    input_price=float(mr["input_price"]),
                    output_price=float(mr["output_price"]),
                    unit_price=float(mr["unit_price"]),
                    role_tags=json.loads(str(mr["role_tags_json"])),
                    native_language=dict(mr).get("native_language"),
                    origin_country=(
                        str(dm["origin_country"])
                        if dm is not None and dm.get("origin_country")
                        else dict(mr).get("origin_country")
                    ),
                    supported_categories=json.loads(str(mr["supported_categories_json"])),
                    latency_class=mr["latency_class"],
                    enabled=bool(dm["enabled"]) if dm is not None else bool(mr["enabled"]),
                    is_free=bool(dm["is_free"]) if dm is not None else default_free,
                    tier=eff_tier,
                    supports_tools=bool(dm["supports_tools"]) if dm is not None else ("tool_use" in modalities),
                    supports_vision=bool(dm["supports_vision"]) if dm is not None else ("vision" in modalities),
                    avg_ttft_ms=float(dm["avg_ttft_ms"]) if dm is not None else 0.0,
                    health_score=float(dm["health_score"]) if dm is not None else 1.0,
                    quality_rank=int(dm.get("quality_rank", 50)) if dm is not None else 50,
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
            pr_dict = dict(pr)
            cb = cb_by_provider.get(pid, {})
            cb_state = CircuitState(str(cb.get("state") or CircuitState.CLOSED.value))
            pool_slots = list(kp_by_provider.get(pid, []))
            has_legacy_secret = self._safe_has_secret(pr["secret_ref"])
            if not pool_slots and has_legacy_secret:
                is_open = cb_state == CircuitState.OPEN
                pool_slots = [
                    ProviderKeySlotStatus(
                        key_slot="key_1",
                        slot_index=1,
                        state=CircuitState.OPEN if is_open else CircuitState.CLOSED,
                        is_active=not is_open,
                        cooldown_until=cb.get("cooldown_until") if is_open else None,
                        last_error_code=cb.get("last_error_code") if is_open else None,
                        failure_count=1 if is_open else 0,
                    )
                ]
            total_keys = len(pool_slots)
            active_keys = sum(1 for s in pool_slots if s.is_active)

            results.append(
                ProviderStatus(
                    id=pid,
                    display_name=str(pr["display_name"]),
                    contour=Contour(str(pr["contour"])),
                    enabled=bool(pr["enabled"]),
                    proxy_policy=ProxyPolicy(str(pr["proxy_policy"])),
                    proxy_profile_id=pr["proxy_profile_id"],
                    geo_pin_country=pr["geo_pin_country"],
                    origin_country=pr_dict.get("origin_country"),
                    base_url=pr["base_url"],
                    runtime_endpoint=pr["runtime_endpoint"],
                    has_secret=(total_keys > 0 or has_legacy_secret),
                    is_free_tier=bool(pr_dict.get("is_free_tier", 0)),
                    is_custom=bool(pr_dict.get("is_custom", 0)),
                    total_key_count=total_keys,
                    active_key_count=active_keys,
                    key_pool=pool_slots,
                    health=ProviderHealth(str(pr["health"])),
                    circuit_state=cb_state,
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

    @staticmethod
    def _normalize_key_list(raw_keys: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in raw_keys:
            for line in str(item).splitlines():
                val = line.strip()
                if val and val not in seen:
                    seen.add(val)
                    cleaned.append(val)
        return cleaned

    async def set_provider_keys(
        self,
        provider_id: str,
        api_keys: list[str],
        *,
        append: bool = True,
    ) -> ProviderKeysStatusResponse | None:
        """Store N API keys for a provider in SecretVault + provider_key_pool without leaking values."""
        incoming = self._normalize_key_list(api_keys)
        if not incoming:
            raise ValueError("At least one non-empty API key is required.")

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return None
            primary_ref = str(row["secret_ref"] or self._vault.build_ref(f"provider:{provider_id}"))

            kp_cur = await conn.execute(
                "SELECT * FROM provider_key_pool WHERE provider_id = ? ORDER BY slot_index ASC;",
                (provider_id,),
            )
            existing_rows = list(await kp_cur.fetchall())
            await kp_cur.close()

            final_secrets: list[str] = []
            seen_secrets: set[str] = set()

            if append:
                if existing_rows:
                    for er in existing_rows:
                        with suppress(Exception):
                            val = self._vault.get_secret(str(er["secret_ref"]))
                            if val and val not in seen_secrets:
                                seen_secrets.add(val)
                                final_secrets.append(val)
                else:
                    with suppress(Exception):
                        legacy_val = self._vault.get_secret(primary_ref)
                        if legacy_val and legacy_val not in seen_secrets:
                            seen_secrets.add(legacy_val)
                            final_secrets.append(legacy_val)

            for sec in incoming:
                if sec not in seen_secrets:
                    seen_secrets.add(sec)
                    final_secrets.append(sec)

            # Remove obsolete key slots beyond new length
            for er in existing_rows:
                if int(er["slot_index"]) > len(final_secrets):
                    with suppress(Exception):
                        self._vault.delete_secret(str(er["secret_ref"]))
                    await conn.execute("DELETE FROM provider_key_pool WHERE id = ?;", (er["id"],))

            # Write all keys into SecretVault and upsert provider_key_pool metadata
            for idx, secret_val in enumerate(final_secrets, start=1):
                slot_name = f"key_{idx}"
                slot_ref = self._vault.build_ref(f"provider:{provider_id}:{slot_name}")
                self._vault.set_secret(slot_ref, secret_val)
                await conn.execute(
                    """
                    INSERT INTO provider_key_pool (
                        id, provider_id, key_slot, slot_index, secret_ref,
                        state, failure_count, last_error_code, last_error_message,
                        cooldown_until, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'CLOSED', 0, NULL, NULL, NULL, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        slot_index = excluded.slot_index,
                        secret_ref = excluded.secret_ref,
                        state = 'CLOSED',
                        failure_count = 0,
                        last_error_code = NULL,
                        last_error_message = NULL,
                        cooldown_until = NULL,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        f"pk:{provider_id}:{slot_name}",
                        provider_id,
                        slot_name,
                        idx,
                        slot_ref,
                        now,
                        now,
                    ),
                )

            # Mirror key_1 into canonical primary secret_ref for full backward compatibility
            self._vault.set_secret(primary_ref, final_secrets[0])
            await conn.execute(
                "UPDATE providers SET secret_ref = ?, updated_at = ? WHERE id = ?;",
                (primary_ref, now, provider_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="SECRET_UPDATED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="provider",
            target_id=provider_id,
            payload={
                "action": "pool_append" if append else "pool_replace",
                "total_keys": len(final_secrets),
            },
        )

        provider = await self.get_provider(provider_id)
        if provider and provider.circuit_state == CircuitState.OPEN:
            err_code = provider.last_error_code or ""
            if err_code.startswith("AUTH_") or err_code in {"RATE_LIMIT", "QUOTA_EXHAUSTED"}:
                await self._circuit_breaker.reset(provider_id, actor="secret_update")
                provider = await self.get_provider(provider_id)

        slots = provider.key_pool if provider else []
        return ProviderKeysStatusResponse(
            provider_id=provider_id,
            total_key_count=len(slots),
            active_key_count=sum(1 for s in slots if s.is_active),
            key_pool=slots,
        )

    async def delete_provider_key_slot(
        self,
        provider_id: str,
        key_slot: str,
    ) -> ProviderKeysStatusResponse | None:
        """Remove a single key slot from a provider's Multi-Key Pool and re-index remaining slots."""
        conn = await self._db.open_connection()
        try:
            p_cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            p_row = await p_cur.fetchone()
            await p_cur.close()
            if p_row is None:
                return None

            kp_cur = await conn.execute(
                "SELECT * FROM provider_key_pool WHERE provider_id = ? ORDER BY slot_index ASC;",
                (provider_id,),
            )
            existing_rows = list(await kp_cur.fetchall())
            await kp_cur.close()
        finally:
            await conn.close()

        if not existing_rows:
            if key_slot == "key_1":
                await self.delete_provider_secret(provider_id)
                return ProviderKeysStatusResponse(
                    provider_id=provider_id,
                    total_key_count=0,
                    active_key_count=0,
                    key_pool=[],
                )
            return None

        remaining_secrets: list[str] = []
        found_slot = False
        for er in existing_rows:
            slot_name = str(er["key_slot"])
            sref = str(er["secret_ref"])
            if slot_name == key_slot:
                found_slot = True
                with suppress(Exception):
                    self._vault.delete_secret(sref)
                continue
            with suppress(Exception):
                val = self._vault.get_secret(sref)
                if val:
                    remaining_secrets.append(val)

        if not found_slot:
            return None

        if not remaining_secrets:
            await self.delete_provider_secret(provider_id)
            return ProviderKeysStatusResponse(
                provider_id=provider_id,
                total_key_count=0,
                active_key_count=0,
                key_pool=[],
            )

        return await self.set_provider_keys(provider_id, remaining_secrets, append=False)

    async def set_provider_secret(self, provider_id: str, secret_value: str) -> bool:
        lines = self._normalize_key_list([secret_value])
        if not lines:
            return False
        res = await self.set_provider_keys(provider_id, lines, append=False)
        return res is not None

    async def delete_provider_secret(self, provider_id: str) -> bool:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return False
            secret_ref = row["secret_ref"] or self._vault.build_ref(f"provider:{provider_id}")

            kp_cur = await conn.execute(
                "SELECT id, secret_ref FROM provider_key_pool WHERE provider_id = ?;",
                (provider_id,),
            )
            kp_rows = list(await kp_cur.fetchall())
            await kp_cur.close()
            for kr in kp_rows:
                with suppress(Exception):
                    self._vault.delete_secret(str(kr["secret_ref"]))
            await conn.execute("DELETE FROM provider_key_pool WHERE provider_id = ?;", (provider_id,))
            await conn.commit()
        finally:
            await conn.close()

        deleted = self._vault.delete_secret(str(secret_ref))
        if deleted or kp_rows:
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
