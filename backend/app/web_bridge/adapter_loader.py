"""Declarative Web-Chat Site Adapter loader, JSON Schema validator, and SQLite CRUD/cooldown tracker."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import aiosqlite
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CircuitState,
    CostTier,
    OriginCountryCode,
    WebAdapterHumanBehavior,
    WebAdapterModelDescriptor,
    WebAdapterNetworkIntercept,
    WebAdapterRecipe,
    WebAdapterSelectors,
    WebAdapterStatus,
    WebAdapterTier,
    WebBridgeTransportName,
    utc_now_iso,
)

logger = logging.getLogger("omniai.web_bridge.loader")

_HIGH_QUALITY_PATTERN = re.compile(
    r"(r1|o3|o1|sonnet|opus|gpt-4o|pro|max|qwq|k1\.5|70b|72b|405b|deepseek-v3)",
    re.IGNORECASE,
)


class WebAdapterValidationError(ValueError):
    """Raised when a declarative web-chat recipe violates web-adapter.schema.json."""


class WebAdapterNotFoundError(KeyError):
    """Raised when a requested web-chat adapter ID does not exist."""


class WebAdapterBuiltinConflictError(ValueError):
    """Raised when attempting to delete a built-in declarative recipe."""


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    norm = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(norm)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _infer_web_model_quality(slug: str, tier: WebAdapterTier) -> int:
    if _HIGH_QUALITY_PATTERN.search(slug):
        return 90 if tier == "flagship_api" else 88
    if tier == "flagship_api":
        return 89
    if tier == "balanced":
        return 80
    return 76


def _map_web_tier_to_cost_tier(tier: WebAdapterTier) -> CostTier:
    if tier == "flagship_api":
        return CostTier.FLAGSHIP_API
    if tier == "balanced":
        return CostTier.SUBSCRIPTION
    return CostTier.LOCAL_FREE


class WebAdapterLoader:
    """Loads, validates, persists, and tracks rate-limits/cooldowns for Web-Chat Site Adapters."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        repo_root: Path,
        audit: AuditLogger | None = None,
        builtin_dir: Path | None = None,
    ) -> None:
        self._db = db
        self._repo_root = repo_root
        self._audit = audit
        self._builtin_dir = builtin_dir or (repo_root / "configs" / "web_adapters")
        schema_path = repo_root / "schemas" / "web-adapter.schema.json"
        schema_obj = json.loads(schema_path.read_text(encoding="utf-8"))
        self._validator = Draft202012Validator(schema_obj, format_checker=FormatChecker())

    def validate_and_normalize(self, raw_input: str | dict[str, Any]) -> WebAdapterRecipe:
        """Validate YAML/JSON string or dict against schemas/web-adapter.schema.json and normalize models."""
        if isinstance(raw_input, str):
            stripped = raw_input.strip()
            if not stripped:
                raise WebAdapterValidationError("Recipe body cannot be empty.")
            try:
                parsed = yaml.safe_load(stripped)
            except yaml.YAMLError as exc:
                raise WebAdapterValidationError(f"Invalid YAML/JSON syntax: {exc}") from exc
        else:
            parsed = raw_input

        if not isinstance(parsed, dict):
            raise WebAdapterValidationError("Recipe root must be a YAML/JSON object.")

        errors = sorted(self._validator.iter_errors(parsed), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            loc = ".".join(str(p) for p in first.path) or "<root>"
            raise WebAdapterValidationError(f"Schema validation failed at {loc}: {first.message}")

        hb_raw = parsed["human_behavior"]
        if int(hb_raw["max_delay_ms"]) < int(hb_raw["min_delay_ms"]):
            raise WebAdapterValidationError(
                "human_behavior.max_delay_ms must be >= human_behavior.min_delay_ms."
            )

        tier = cast("WebAdapterTier", str(parsed["tier"]))
        normalized_models: list[WebAdapterModelDescriptor] = []
        seen_slugs: set[str] = set()
        for item in parsed["models"]:
            if isinstance(item, str):
                slug = item.strip()
                desc = WebAdapterModelDescriptor(
                    slug=slug,
                    display_name=slug,
                    context_length=128000,
                    quality_rank=_infer_web_model_quality(slug, tier),
                )
            else:
                slug = str(item["slug"]).strip()
                q_rank = (
                    int(item["quality_rank"])
                    if "quality_rank" in item and item["quality_rank"] is not None
                    else _infer_web_model_quality(slug, tier)
                )
                desc = WebAdapterModelDescriptor(
                    slug=slug,
                    display_name=str(item.get("display_name") or slug).strip(),
                    context_length=int(item.get("context_length") or 128000),
                    quality_rank=q_rank,
                    supports_tools=bool(item.get("supports_tools", False)),
                    supports_vision=bool(item.get("supports_vision", False)),
                )
            if desc.slug not in seen_slugs:
                seen_slugs.add(desc.slug)
                normalized_models.append(desc)

        sel_raw = parsed["selectors"]
        ni_raw = parsed["network_intercept"]

        return WebAdapterRecipe(
            schema_version=str(parsed.get("schema_version") or "1.0"),
            id=str(parsed["id"]).strip(),
            display_name=str(parsed["display_name"]).strip(),
            base_url=str(parsed["base_url"]).strip(),
            origin_country=cast("OriginCountryCode", str(parsed["origin_country"]).strip()),
            tier=tier,
            enabled=bool(parsed.get("enabled", True)),
            antibot_strictness=parsed["antibot_strictness"],
            models=normalized_models,
            selectors=WebAdapterSelectors(
                input=list(sel_raw["input"]),
                submit_button=list(sel_raw["submit_button"]),
                stop_button=list(sel_raw.get("stop_button") or []),
                response_container=list(sel_raw["response_container"]),
                new_chat_button=list(sel_raw.get("new_chat_button") or []),
                captcha_indicators=list(sel_raw["captcha_indicators"]),
                login_indicators=list(sel_raw.get("login_indicators") or []),
            ),
            network_intercept=WebAdapterNetworkIntercept(
                sse_url_patterns=list(ni_raw["sse_url_patterns"]),
                json_content_paths=list(
                    ni_raw.get("json_content_paths")
                    or [
                        "choices.0.delta.content",
                        "v",
                        "completion",
                        "delta.text",
                        "text",
                    ]
                ),
            ),
            human_behavior=WebAdapterHumanBehavior(
                typing_mode=hb_raw["typing_mode"],
                min_delay_ms=int(hb_raw["min_delay_ms"]),
                max_delay_ms=int(hb_raw["max_delay_ms"]),
                cooldown_between_requests_sec=float(hb_raw["cooldown_between_requests_sec"]),
                max_requests_per_hour=int(hb_raw["max_requests_per_hour"]),
            ),
        )

    def load_builtin_files(self) -> list[WebAdapterRecipe]:
        """Load and validate all YAML recipes from configs/web_adapters/*.yaml."""
        if not self._builtin_dir.exists():
            return []
        recipes: list[WebAdapterRecipe] = []
        for path in sorted(self._builtin_dir.glob("*.yaml")):
            raw_text = path.read_text(encoding="utf-8")
            recipes.append(self.validate_and_normalize(raw_text))
        return recipes

    async def sync_builtin_adapters(self) -> int:
        """Seed built-in declarative YAML recipes into SQLite and provider/model tables."""
        builtins = self.load_builtin_files()
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            for recipe in builtins:
                cur = await conn.execute(
                    "SELECT enabled, is_builtin FROM web_bridge_adapters WHERE id = ?;",
                    (recipe.id,),
                )
                existing = await cur.fetchone()
                await cur.close()

                effective_enabled = (
                    bool(existing["enabled"]) if existing is not None else recipe.enabled
                )
                recipe_copy = recipe.model_copy(update={"enabled": effective_enabled})
                await conn.execute(
                    """
                    INSERT INTO web_bridge_adapters (
                        id, is_builtin, enabled, recipe_json, updated_at
                    ) VALUES (?, 1, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        recipe_json = CASE
                            WHEN web_bridge_adapters.is_builtin = 1 THEN excluded.recipe_json
                            ELSE web_bridge_adapters.recipe_json
                        END,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        recipe.id,
                        1 if effective_enabled else 0,
                        json.dumps(recipe_copy.model_dump(mode="json"), ensure_ascii=False),
                        now,
                    ),
                )
                await self._sync_recipe_to_provider_tables(
                    conn,
                    recipe_copy,
                    enabled=effective_enabled,
                    is_custom=False,
                    now=now,
                )

            # Also ensure any persisted custom adapters are synced into providers/models
            c_cur = await conn.execute(
                "SELECT enabled, recipe_json FROM web_bridge_adapters WHERE is_builtin = 0;"
            )
            custom_rows = list(await c_cur.fetchall())
            await c_cur.close()
            for crow in custom_rows:
                c_recipe = WebAdapterRecipe.model_validate(json.loads(str(crow["recipe_json"])))
                await self._sync_recipe_to_provider_tables(
                    conn,
                    c_recipe,
                    enabled=bool(crow["enabled"]),
                    is_custom=True,
                    now=now,
                )
            await conn.commit()
        finally:
            await conn.close()
        return len(builtins)

    async def _sync_recipe_to_provider_tables(
        self,
        conn: aiosqlite.Connection,
        recipe: WebAdapterRecipe,
        *,
        enabled: bool,
        is_custom: bool,
        now: str,
    ) -> None:
        cost_tier = _map_web_tier_to_cost_tier(recipe.tier)
        await conn.execute(
            """
            INSERT INTO providers (
                id, display_name, contour, enabled, proxy_policy, proxy_profile_id,
                geo_pin_country, origin_country, secret_ref, base_url, runtime_endpoint,
                is_free_tier, is_custom, created_at, updated_at
            ) VALUES (?, ?, 'web_handoff', ?, 'DIRECT', NULL, NULL, ?, NULL, ?, NULL, 1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                display_name = excluded.display_name,
                contour = 'web_handoff',
                enabled = excluded.enabled,
                origin_country = excluded.origin_country,
                base_url = excluded.base_url,
                is_free_tier = 1,
                is_custom = excluded.is_custom,
                updated_at = excluded.updated_at;
            """,
            (
                recipe.id,
                recipe.display_name,
                1 if enabled else 0,
                recipe.origin_country,
                recipe.base_url,
                1 if is_custom else 0,
                now,
                now,
            ),
        )
        await conn.execute(
            """
            INSERT INTO circuit_breakers (
                id, provider_id, model_id, state, failure_count,
                failure_threshold, consecutive_successes, geo_blocked, updated_at
            ) VALUES (?, ?, NULL, ?, 0, 3, 0, 0, ?)
            ON CONFLICT(id) DO NOTHING;
            """,
            (f"cb:{recipe.id}", recipe.id, CircuitState.CLOSED.value, now),
        )
        await conn.execute(
            """
            INSERT INTO quota_buckets (
                id, provider_id, model_id, quota_mode, window_name, window_seconds,
                limit_units, used_units, budget_currency, budget_limit, budget_spent, updated_at
            ) VALUES (?, ?, NULL, 'heuristic_window', '1h_requests', 3600, ?, 0, 'NONE', 0, 0, ?)
            ON CONFLICT(id) DO UPDATE SET
                limit_units = excluded.limit_units,
                updated_at = excluded.updated_at;
            """,
            (
                f"qb:{recipe.id}:1h_requests",
                recipe.id,
                float(recipe.human_behavior.max_requests_per_hour),
                now,
            ),
        )

        all_categories = list(range(1, 26))
        native_lang = "ru" if recipe.origin_country == "RU" else "en"
        for m in recipe.models:
            full_id = f"{recipe.id}/{m.slug}"
            modalities = ["text", "code"]
            if m.supports_vision:
                modalities.append("vision")
            if m.supports_tools:
                modalities.append("tool_use")
            role_tags = ["web_bridge", "free"]
            if m.quality_rank >= 86:
                role_tags.append("reasoning")

            await conn.execute(
                """
                INSERT INTO models (
                    id, provider_id, model_slug, display_name, cost_tier, modalities_json,
                    context_window, max_output_tokens, currency, billing_unit,
                    input_price, output_price, unit_price, role_tags_json,
                    native_language, origin_country, supported_categories_json,
                    latency_class, enabled, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 8192, 'NONE', 'subscription_included', 0.0, 0.0, 0.0, ?, ?, ?, ?, 'balanced', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    display_name = excluded.display_name,
                    cost_tier = excluded.cost_tier,
                    modalities_json = excluded.modalities_json,
                    context_window = excluded.context_window,
                    role_tags_json = excluded.role_tags_json,
                    native_language = excluded.native_language,
                    origin_country = excluded.origin_country,
                    enabled = excluded.enabled;
                """,
                (
                    full_id,
                    recipe.id,
                    m.slug,
                    m.display_name,
                    cost_tier.value,
                    json.dumps(modalities),
                    m.context_length,
                    json.dumps(role_tags),
                    native_lang,
                    recipe.origin_country,
                    json.dumps(all_categories),
                    1 if enabled else 0,
                    now,
                ),
            )
            await conn.execute(
                """
                INSERT INTO discovered_models (
                    id, provider_id, model_slug, display_name, tier, is_free,
                    context_length, supports_tools, supports_vision, origin_country,
                    avg_ttft_ms, health_score, quality_rank, is_dynamic, last_seen_at, enabled
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0.0, 1.0, ?, 1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    display_name = excluded.display_name,
                    tier = excluded.tier,
                    is_free = 1,
                    context_length = excluded.context_length,
                    supports_tools = excluded.supports_tools,
                    supports_vision = excluded.supports_vision,
                    origin_country = excluded.origin_country,
                    quality_rank = excluded.quality_rank,
                    last_seen_at = excluded.last_seen_at,
                    enabled = excluded.enabled;
                """,
                (
                    full_id,
                    recipe.id,
                    m.slug,
                    m.display_name,
                    recipe.tier,
                    m.context_length,
                    1 if m.supports_tools else 0,
                    1 if m.supports_vision else 0,
                    recipe.origin_country,
                    m.quality_rank,
                    now,
                    1 if enabled else 0,
                ),
            )

    @staticmethod
    def _prune_window_timestamps(raw_json: str | None, now_dt: datetime) -> list[str]:
        cutoff = now_dt - timedelta(hours=1)
        try:
            items = json.loads(raw_json or "[]")
        except json.JSONDecodeError:
            return []
        if not isinstance(items, list):
            return []
        fresh: list[str] = []
        for ts in items:
            if not isinstance(ts, str):
                continue
            parsed = _parse_iso_utc(ts)
            if parsed is not None and parsed >= cutoff:
                fresh.append(ts)
        return fresh

    def _row_to_status(
        self,
        row: Any,
        *,
        available_transports: list[WebBridgeTransportName],
        preferred_transport: WebBridgeTransportName | None = None,
        now_dt: datetime | None = None,
    ) -> WebAdapterStatus:
        ref_now = now_dt or datetime.now(tz=UTC)
        recipe = WebAdapterRecipe.model_validate(json.loads(str(row["recipe_json"])))
        enabled = bool(row["enabled"])
        cd_raw = row["cooldown_until"]
        cd_dt = _parse_iso_utc(str(cd_raw)) if cd_raw else None
        in_cooldown = cd_dt is not None and cd_dt > ref_now
        effective_cd = str(cd_raw) if in_cooldown else None

        fresh_window = self._prune_window_timestamps(row["requests_window_json"], ref_now)
        used_last_hour = len(fresh_window)
        remaining = max(0, recipe.human_behavior.max_requests_per_hour - used_last_hour)

        return WebAdapterStatus(
            id=recipe.id,
            display_name=recipe.display_name,
            base_url=recipe.base_url,
            origin_country=recipe.origin_country,
            tier=recipe.tier,
            enabled=enabled,
            is_builtin=bool(row["is_builtin"]),
            antibot_strictness=recipe.antibot_strictness,
            models=recipe.models,
            selectors=recipe.selectors,
            network_intercept=recipe.network_intercept,
            human_behavior=recipe.human_behavior,
            available_transports=list(available_transports),
            preferred_transport=preferred_transport,
            in_cooldown=in_cooldown,
            cooldown_until=effective_cd,
            last_error_code=row["last_error_code"],
            last_error_message=row["last_error_message"],
            requests_last_hour=used_last_hour,
            remaining_requests_this_hour=remaining,
            last_transport=row["last_transport"],
            updated_at=str(row["updated_at"]),
        )

    async def list_adapters(
        self,
        *,
        available_transports: list[WebBridgeTransportName] | None = None,
    ) -> list[WebAdapterStatus]:
        transports = available_transports or []
        now_dt = datetime.now(tz=UTC)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM web_bridge_adapters ORDER BY is_builtin DESC, id ASC;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()
        return [
            self._row_to_status(r, available_transports=transports, now_dt=now_dt)
            for r in rows
        ]

    async def get_adapter(
        self,
        adapter_id: str,
        *,
        available_transports: list[WebBridgeTransportName] | None = None,
    ) -> WebAdapterStatus:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()
        if row is None:
            raise WebAdapterNotFoundError(f"Web adapter {adapter_id!r} not found.")
        return self._row_to_status(row, available_transports=available_transports or [])

    async def get_recipe(self, adapter_id: str) -> WebAdapterRecipe:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT recipe_json, enabled FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()
        if row is None:
            raise WebAdapterNotFoundError(f"Web adapter {adapter_id!r} not found.")
        recipe = WebAdapterRecipe.model_validate(json.loads(str(row["recipe_json"])))
        return recipe.model_copy(update={"enabled": bool(row["enabled"])})

    async def upsert_custom_adapter(
        self,
        *,
        raw_recipe: str | None = None,
        recipe_dict: dict[str, Any] | None = None,
        available_transports: list[WebBridgeTransportName] | None = None,
    ) -> WebAdapterStatus:
        if raw_recipe is not None and raw_recipe.strip():
            recipe = self.validate_and_normalize(raw_recipe)
        elif recipe_dict is not None:
            recipe = self.validate_and_normalize(recipe_dict)
        else:
            raise WebAdapterValidationError("Either raw_recipe (YAML/JSON) or recipe object is required.")

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT is_builtin FROM web_bridge_adapters WHERE id = ?;",
                (recipe.id,),
            )
            existing = await cur.fetchone()
            await cur.close()
            if existing is not None and bool(existing["is_builtin"]):
                raise WebAdapterValidationError(
                    f"Adapter id {recipe.id!r} is reserved by a built-in recipe. Choose a unique custom id."
                )

            await conn.execute(
                """
                INSERT INTO web_bridge_adapters (
                    id, is_builtin, enabled, recipe_json, updated_at
                ) VALUES (?, 0, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    enabled = excluded.enabled,
                    recipe_json = excluded.recipe_json,
                    updated_at = excluded.updated_at;
                """,
                (
                    recipe.id,
                    1 if recipe.enabled else 0,
                    json.dumps(recipe.model_dump(mode="json"), ensure_ascii=False),
                    now,
                ),
            )
            await self._sync_recipe_to_provider_tables(
                conn,
                recipe,
                enabled=recipe.enabled,
                is_custom=True,
                now=now,
            )
            await conn.commit()
        finally:
            await conn.close()

        if self._audit is not None:
            await self._audit.log_event(
                event_type="WEB_ADAPTER_UPSERTED",
                actor="user",
                severity=AuditSeverity.INFO,
                target_type="web_adapter",
                target_id=recipe.id,
                payload={"base_url": recipe.base_url, "models": [m.slug for m in recipe.models]},
            )
        return await self.get_adapter(recipe.id, available_transports=available_transports)

    async def patch_adapter(
        self,
        adapter_id: str,
        *,
        enabled: bool | None = None,
        reset_cooldown: bool = False,
        available_transports: list[WebBridgeTransportName] | None = None,
    ) -> WebAdapterStatus:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise WebAdapterNotFoundError(f"Web adapter {adapter_id!r} not found.")

            new_enabled = bool(row["enabled"]) if enabled is None else enabled
            recipe = WebAdapterRecipe.model_validate(json.loads(str(row["recipe_json"]))).model_copy(
                update={"enabled": new_enabled}
            )
            if reset_cooldown:
                await conn.execute(
                    """
                    UPDATE web_bridge_adapters
                    SET enabled = ?,
                        recipe_json = ?,
                        cooldown_until = NULL,
                        last_error_code = NULL,
                        last_error_message = NULL,
                        updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        1 if new_enabled else 0,
                        json.dumps(recipe.model_dump(mode="json"), ensure_ascii=False),
                        now,
                        adapter_id,
                    ),
                )
                await conn.execute(
                    """
                    UPDATE circuit_breakers
                    SET state = 'CLOSED', failure_count = 0, cooldown_until = NULL,
                        last_error_code = NULL, last_error_message = NULL, updated_at = ?
                    WHERE provider_id = ?;
                    """,
                    (now, adapter_id),
                )
            else:
                await conn.execute(
                    """
                    UPDATE web_bridge_adapters
                    SET enabled = ?, recipe_json = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        1 if new_enabled else 0,
                        json.dumps(recipe.model_dump(mode="json"), ensure_ascii=False),
                        now,
                        adapter_id,
                    ),
                )

            await self._sync_recipe_to_provider_tables(
                conn,
                recipe,
                enabled=new_enabled,
                is_custom=not bool(row["is_builtin"]),
                now=now,
            )
            await conn.commit()
        finally:
            await conn.close()
        return await self.get_adapter(adapter_id, available_transports=available_transports)

    async def delete_custom_adapter(self, adapter_id: str) -> None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT is_builtin FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise WebAdapterNotFoundError(f"Web adapter {adapter_id!r} not found.")
            if bool(row["is_builtin"]):
                raise WebAdapterBuiltinConflictError(
                    f"Built-in recipe {adapter_id!r} cannot be deleted; disable it instead."
                )

            await conn.execute("DELETE FROM web_bridge_adapters WHERE id = ?;", (adapter_id,))

            ref_cur = await conn.execute(
                "SELECT COUNT(*) FROM routing_receipts WHERE provider_id = ?;",
                (adapter_id,),
            )
            ref_cnt = int((await ref_cur.fetchone() or [0])[0])
            await ref_cur.close()

            if ref_cnt == 0:
                await conn.execute("DELETE FROM discovered_models WHERE provider_id = ?;", (adapter_id,))
                await conn.execute("DELETE FROM models WHERE provider_id = ?;", (adapter_id,))
                await conn.execute("DELETE FROM providers WHERE id = ?;", (adapter_id,))
            else:
                await conn.execute("UPDATE discovered_models SET enabled = 0 WHERE provider_id = ?;", (adapter_id,))
                await conn.execute("UPDATE models SET enabled = 0 WHERE provider_id = ?;", (adapter_id,))
                await conn.execute("UPDATE providers SET enabled = 0 WHERE id = ?;", (adapter_id,))
            await conn.commit()
        finally:
            await conn.close()

        if self._audit is not None:
            await self._audit.log_event(
                event_type="WEB_ADAPTER_DELETED",
                actor="user",
                severity=AuditSeverity.WARN,
                target_type="web_adapter",
                target_id=adapter_id,
                payload={},
            )

    async def check_executable(
        self,
        adapter_id: str,
        *,
        enforce_pacing_gap: bool = False,
    ) -> tuple[bool, str | None]:
        """Check whether adapter is enabled, out of cooldown, and under hourly request cap."""
        now_dt = datetime.now(tz=UTC)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None:
            return False, "web adapter not found"
        if not bool(row["enabled"]):
            return False, "web adapter disabled"

        cd_raw = row["cooldown_until"]
        cd_dt = _parse_iso_utc(str(cd_raw)) if cd_raw else None
        if cd_dt is not None and cd_dt > now_dt:
            err_code = str(row["last_error_code"] or "COOLDOWN")
            return False, f"in cooldown until {cd_raw} ({err_code})"

        recipe = WebAdapterRecipe.model_validate(json.loads(str(row["recipe_json"])))
        fresh_window = self._prune_window_timestamps(row["requests_window_json"], now_dt)
        if len(fresh_window) >= recipe.human_behavior.max_requests_per_hour:
            return (
                False,
                f"hourly limit exhausted ({len(fresh_window)}/{recipe.human_behavior.max_requests_per_hour} req/h)",
            )

        if enforce_pacing_gap and row["last_request_at"]:
            last_dt = _parse_iso_utc(str(row["last_request_at"]))
            gap_sec = recipe.human_behavior.cooldown_between_requests_sec
            if last_dt is not None and gap_sec > 0:
                elapsed = (now_dt - last_dt).total_seconds()
                if elapsed < gap_sec:
                    return False, f"pacing cooldown ({gap_sec - elapsed:.1f}s remaining)"

        return True, None

    async def record_request(self, adapter_id: str, transport: str) -> None:
        now_dt = datetime.now(tz=UTC)
        now_iso = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT requests_window_json FROM web_bridge_adapters WHERE id = ?;",
                (adapter_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return
            fresh_window = self._prune_window_timestamps(row["requests_window_json"], now_dt)
            fresh_window.append(now_iso)
            await conn.execute(
                """
                UPDATE web_bridge_adapters
                SET requests_window_json = ?,
                    last_request_at = ?,
                    last_transport = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (json.dumps(fresh_window), now_iso, transport, now_iso, adapter_id),
            )
            await conn.execute(
                """
                UPDATE quota_buckets
                SET used_units = ?, updated_at = ?
                WHERE id = ?;
                """,
                (float(len(fresh_window)), now_iso, f"qb:{adapter_id}:1h_requests"),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def set_cooldown(
        self,
        adapter_id: str,
        *,
        error_code: str,
        message: str,
        cooldown_sec: int = 300,
    ) -> str:
        now_dt = datetime.now(tz=UTC)
        now_iso = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        until_iso = (
            (now_dt + timedelta(seconds=max(5, cooldown_sec)))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE web_bridge_adapters
                SET cooldown_until = ?,
                    last_error_code = ?,
                    last_error_message = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (until_iso, error_code, message[:300], now_iso, adapter_id),
            )
            await conn.commit()
        finally:
            await conn.close()
        return until_iso
