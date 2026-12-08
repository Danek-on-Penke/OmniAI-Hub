# ruff: noqa: RUF001
"""Stage 6A Dynamic 500+ Model Catalog Auto-Discovery (ModelCatalogSync) and 1-Click Auto-Ingest."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlparse

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    CatalogListResponse,
    CatalogSyncResponse,
    CircuitState,
    Contour,
    CostTier,
    CustomProviderIngestRequest,
    CustomProviderIngestResponse,
    DiscoveredModelItem,
    DiscoveredModelTier,
    OriginCountryCode,
    ProviderCatalogSyncResult,
    ProviderHealth,
    ProxyPolicy,
    QuotaMode,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SecretVault
from app.network.proxy_router import ProxyConfigError, ProxyRouter
from app.providers.quota_ledger import QuotaLedgerService
from app.providers.registry import ProviderRegistryService

logger = logging.getLogger("omniai.providers.catalog")

# Aggregators whose /v1/models catalog can be fetched publicly even before adding a key.
_PUBLIC_CATALOG_PROVIDERS = frozenset(
    {
        "openrouter",
        "together",
        "deepinfra",
        "chutes",
        "huggingface",
    }
)

# Providers whose developer / API tiers default to free rate-limited quotas when pricing metadata is omitted.
_DEFAULT_FREE_TIER_PROVIDERS = frozenset(
    {
        "groq",
        "cerebras",
        "sambanova",
        "github_models",
        "nvidia_nim",
        "cloudflare_ai",
        "chutes",
    }
)

# Specialized non-OpenAI media/search endpoints that do not expose a /models list API.
_SKIP_LIVE_MODELS_SCAN = frozenset(
    {
        "mock",
        "mock_cli",
        "fal_ai",
        "replicate",
        "fish_audio",
        "elevenlabs",
        "salute_speech",
        "exa",
        "tavily",
        "perplexity",
        "comfyui_local",
        "f5_tts_local",
        "gigaam_whisper_local",
        "slidev_marp_local",
    }
)

_RU_FAMILY_KEYWORDS = (
    "gigachat",
    "yandex",
    "salute",
    "alice",
    "vikhr",
    "saiga",
    "rugpt",
    "t-pro",
    "t-lite",
    "cotype",
    "sber",
)

_CN_FAMILY_KEYWORDS = (
    "deepseek",
    "qwen",
    "qwq",
    "qvq",
    "kimi",
    "moonshot",
    "glm",
    "chatglm",
    "zhipu",
    "baichuan",
    "minimax",
    "internlm",
    "stepfun",
    "hunyuan",
    "doubao",
    "ernie",
    "01-ai",
    "/yi-",
    "yi-1.5",
    "yi-34b",
    "yi-large",
    "yi-lightning",
)

_EU_FAMILY_KEYWORDS = (
    "mistral",
    "mixtral",
    "codestral",
    "pixtral",
    "ministral",
    "devstral",
    "magistral",
    "aleph",
)

_NON_CHAT_MODEL_HINTS = (
    "embed",
    "bge-",
    "e5-",
    "whisper",
    "tts",
    "moderation",
    "rerank",
    "guard",
    "dall-e",
    "flux",
    "stable-diffusion",
    "sdxl",
)

_CYR_TO_LAT: dict[str, str] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}


@dataclass(slots=True)
class ClassifiedModelSpec:
    model_slug: str
    display_name: str
    tier: DiscoveredModelTier
    cost_tier: CostTier
    is_free: bool
    context_length: int
    supports_tools: bool
    supports_vision: bool
    origin_country: OriginCountryCode
    quality_rank: int
    input_price_per_1m: float = 0.0
    output_price_per_1m: float = 0.0


def _slugify_provider_id(name: str, base_url: str) -> str:
    lowered = name.strip().lower()
    translit = "".join(_CYR_TO_LAT.get(ch, ch) for ch in lowered)
    slug = re.sub(r"[^a-z0-9]+", "_", translit).strip("_")
    if not slug:
        digest = hashlib.sha256(f"{name}|{base_url}".encode()).hexdigest()[:8]
        slug = f"endpoint_{digest}"
    if not slug.startswith("custom_"):
        slug = f"custom_{slug}"
    return slug[:48].rstrip("_")


def classify_origin_country(
    model_slug: str,
    display_name: str = "",
    *,
    provider_contour: str = "direct_api",
    provider_origin: str | None = None,
) -> OriginCountryCode:
    """Infer model origin_country ('US' | 'CN' | 'EU' | 'RU' | 'LOCAL') from model family."""
    haystack = f"{model_slug} {display_name}".lower()
    if any(kw in haystack for kw in _RU_FAMILY_KEYWORDS):
        return "RU"
    if any(kw in haystack for kw in _CN_FAMILY_KEYWORDS) or re.search(r"(?:^|[/\-_])yi(?:[/\-_]|$)", haystack):
        return "CN"
    if any(kw in haystack for kw in _EU_FAMILY_KEYWORDS):
        return "EU"

    if provider_contour == Contour.LOCAL_RUNTIME.value:
        return "LOCAL"
    norm_prov = (provider_origin or "").strip().upper()
    if norm_prov in {"US", "CN", "EU", "RU", "LOCAL"}:
        return cast("OriginCountryCode", norm_prov)
    return "US"


def classify_model_quality_rank(
    model_slug: str,
    display_name: str = "",
    context_length: int = 128000,
) -> int:
    """Compute quality rank (1..100) boosting large reasoning & flagship models in free and paid pools."""
    text = f"{model_slug} {display_name}".lower()

    # Small parameter models (1B..9B) should not receive flagship boosts even if named "r1-distill-qwen-7b"
    is_tiny = bool(re.search(r"(?:^|[^0-9])(?:0\.5|1|1\.5|2|3|4)b(?:[^0-9a-z]|$)", text)) or any(
        tok in text for tok in ("nano", "flash-lite", " flash lite")
    )
    is_small = bool(re.search(r"(?:^|[^0-9])(?:7|8|9|11|12|14)b(?:[^0-9a-z]|$)", text))

    if is_tiny:
        return 34

    # Top reasoning / ultra-large flagship models
    if any(
        tok in text
        for tok in (
            "405b",
            "671b",
            "253b",
            "235b",
            "claude-opus",
            "/opus",
            "-opus",
            "claude-sonnet-4",
            "claude-3.7-sonnet",
            "claude-3-7-sonnet",
            "claude-3.5-sonnet",
            "claude-3-5-sonnet",
            "gpt-6",
            "gpt-5",
            "gpt-4.5",
            "o3-pro",
            "o1-pro",
            "gemini-2.5-pro",
            "gemini-2.0-pro",
            "kimi-k3",
            "kimi-k2",
            "qwen-max",
            "nemotron-ultra",
        )
    ) or re.search(r"(?:^|[/\-_])o3(?:$|[/\-_:])", text):
        return 95

    # Major reasoning & 70B+ flagship class (r1, deepseek-v3, qwen-2.5-72b, 70b+, sonnet, pro)
    if not is_small and (
        any(
            tok in text
            for tok in (
                "deepseek-r1",
                "deepseek-v3",
                "deepseek-chat-v3",
                "qwen-2.5-72b",
                "qwen2.5-72b",
                "qwq",
                "qvq",
                "sonnet",
                "mistral-large",
                "command-a",
                "120b",
                "90b",
                "72b",
                "70b",
            )
        )
        or re.search(r"(?:^|[/\-_ ])(?:r1|o1|o4|pro)(?:$|[/\-_: ])", text)
    ):
        return 88

    # Mid-high balanced models (24B..34B, GPT-4o, Flash, Codestral, Haiku, o3-mini / o4-mini)
    if any(
        tok in text
        for tok in (
            "o3-mini",
            "o4-mini",
            "gpt-4o",
            "gpt-4.1",
            "gemini-2.5-flash",
            "gemini-2.0-flash",
            "codestral",
            "devstral",
            "haiku",
            "phi-4",
            "32b",
            "34b",
            "27b",
            "24b",
            "22b",
        )
    ):
        return 72 if "mini" not in text else 65

    if is_small or "mini" in text or "small" in text or "lite" in text:
        return 48

    if context_length >= 200_000:
        return 68
    return 58


def _parse_price_per_1m(raw_val: Any) -> float | None:
    if raw_val is None:
        return None
    try:
        val = float(str(raw_val).strip())
    except (ValueError, TypeError):
        return None
    if val < 0:
        return None
    # OpenRouter reports per-token price (e.g. 0.000003 -> $3/1M), whereas some APIs report per-1M directly.
    if 0 < val < 0.01:
        return round(val * 1_000_000.0, 6)
    return round(val, 6)


def _extract_context_length(raw: dict[str, Any], slug_lower: str) -> int:
    candidates: list[Any] = [
        raw.get("context_length"),
        raw.get("context_window"),
        raw.get("max_context_length"),
        raw.get("inputTokenLimit"),
        raw.get("max_model_len"),
    ]
    top_prov = raw.get("top_provider")
    if isinstance(top_prov, dict):
        candidates.append(top_prov.get("context_length"))
    details = raw.get("details")
    if isinstance(details, dict):
        candidates.append(details.get("context_length"))

    for c in candidates:
        if c is not None:
            try:
                parsed = int(float(c))
                if parsed >= 512:
                    return parsed
            except (ValueError, TypeError):
                continue

    if "1m" in slug_lower or "gemini-1.5" in slug_lower or "gemini-2." in slug_lower:
        return 1_000_000
    if "claude-3" in slug_lower or "claude-sonnet" in slug_lower or "claude-opus" in slug_lower:
        return 200_000
    if any(k in slug_lower for k in ("128k", "gpt-4o", "llama-3.1", "llama-3.3", "deepseek", "qwen", "mistral")):
        return 128_000
    return 32_768


def _detect_tools_and_vision(raw: dict[str, Any], slug_lower: str) -> tuple[bool, bool]:
    if any(h in slug_lower for h in _NON_CHAT_MODEL_HINTS):
        return False, False

    supports_tools: bool | None = None
    supports_vision: bool | None = None

    supp_params = raw.get("supported_parameters")
    if isinstance(supp_params, list):
        lower_params = {str(x).lower() for x in supp_params}
        supports_tools = bool({"tools", "tool_choice", "functions"} & lower_params)

    caps = raw.get("capabilities")
    if isinstance(caps, dict):
        if "function_calling" in caps or "tool_use" in caps or "tools" in caps:
            supports_tools = bool(
                caps.get("function_calling") or caps.get("tool_use") or caps.get("tools")
            )
        if "vision" in caps:
            supports_vision = bool(caps.get("vision"))

    arch = raw.get("architecture")
    if isinstance(arch, dict):
        in_mods = arch.get("input_modalities")
        if isinstance(in_mods, list):
            supports_vision = any("image" in str(m).lower() or "video" in str(m).lower() for m in in_mods)
        elif isinstance(arch.get("modality"), str):
            supports_vision = "image" in str(arch["modality"]).lower()

    if supports_vision is None:
        supports_vision = any(
            v in slug_lower
            for v in (
                "vision",
                "-vl",
                "vl-",
                "/vl",
                "pixtral",
                "qvq",
                "gpt-4o",
                "gpt-4.1",
                "gpt-5",
                "gpt-6",
                "claude-3",
                "claude-sonnet",
                "claude-opus",
                "gemini-1.5",
                "gemini-2",
                "gemma-3-12b",
                "gemma-3-27b",
                "llama-4",
            )
        )

    if supports_tools is None:
        if "r1-zero" in slug_lower:
            supports_tools = False
        else:
            supports_tools = any(
                t in slug_lower
                for t in (
                    "gpt-4",
                    "gpt-5",
                    "gpt-6",
                    "o3",
                    "o4",
                    "claude",
                    "gemini",
                    "qwen",
                    "llama-3.1",
                    "llama-3.3",
                    "llama-4",
                    "mistral",
                    "codestral",
                    "deepseek-v3",
                    "deepseek-chat",
                    "kimi",
                    "glm-4",
                    "command",
                    "instruct",
                )
            )

    return bool(supports_tools), bool(supports_vision)


def classify_discovered_model(
    raw: dict[str, Any],
    *,
    provider_id: str,
    provider_contour: str = "direct_api",
    provider_origin: str | None = None,
    force_free_tier: bool = False,
) -> ClassifiedModelSpec | None:
    """Normalize and classify a raw model entry from OpenAI /v1/models, OpenRouter, Ollama, or Google."""
    raw_slug = str(raw.get("id") or raw.get("model") or raw.get("name") or "").strip()
    if not raw_slug:
        return None
    if provider_id == "gemini" and raw_slug.startswith("models/"):
        raw_slug = raw_slug.removeprefix("models/")

    slug_lower = raw_slug.lower()
    raw_name = str(
        raw.get("display_name")
        or raw.get("friendly_name")
        or (raw.get("name") if raw.get("id") else "")
        or raw_slug
    ).strip()
    if not raw_name:
        raw_name = raw_slug

    pricing = raw.get("pricing")
    in_price: float | None = None
    out_price: float | None = None
    if isinstance(pricing, dict):
        in_price = _parse_price_per_1m(pricing.get("prompt") if "prompt" in pricing else pricing.get("input"))
        out_price = _parse_price_per_1m(
            pricing.get("completion") if "completion" in pricing else pricing.get("output")
        )

    explicit_zero_price = in_price is not None and out_price is not None and in_price == 0.0 and out_price == 0.0
    has_free_marker = (
        ":free" in slug_lower
        or slug_lower.endswith("-free")
        or "(free)" in raw_name.lower()
        or bool(raw.get("is_free"))
    )

    is_free = bool(
        force_free_tier
        or provider_contour == Contour.LOCAL_RUNTIME.value
        or has_free_marker
        or explicit_zero_price
        or (
            provider_id in _DEFAULT_FREE_TIER_PROVIDERS
            and in_price is None
            and out_price is None
        )
    )

    context_len = _extract_context_length(raw, slug_lower)
    supports_tools, supports_vision = _detect_tools_and_vision(raw, slug_lower)
    origin_country = classify_origin_country(
        raw_slug,
        raw_name,
        provider_contour=provider_contour,
        provider_origin=provider_origin,
    )
    quality_rank = classify_model_quality_rank(raw_slug, raw_name, context_len)

    eff_in_price = 0.0 if is_free else (in_price if in_price is not None else 0.3)
    eff_out_price = 0.0 if is_free else (out_price if out_price is not None else 1.0)

    if is_free:
        tier: DiscoveredModelTier = "local_free"
        cost_tier = CostTier.LOCAL_FREE
    elif quality_rank >= 82 or eff_out_price >= 4.0:
        tier = "flagship_api"
        cost_tier = CostTier.FLAGSHIP_API
    elif quality_rank >= 64 or eff_out_price >= 0.8:
        tier = "balanced"
        cost_tier = CostTier.CHEAP_API
    else:
        tier = "cheap_api"
        cost_tier = CostTier.CHEAP_API

    return ClassifiedModelSpec(
        model_slug=raw_slug,
        display_name=raw_name,
        tier=tier,
        cost_tier=cost_tier,
        is_free=is_free,
        context_length=context_len,
        supports_tools=supports_tools,
        supports_vision=supports_vision,
        origin_country=origin_country,
        quality_rank=quality_rank,
        input_price_per_1m=eff_in_price,
        output_price_per_1m=eff_out_price,
    )


def extract_raw_models_list(payload: Any) -> list[dict[str, Any]]:
    """Extract raw model objects from OpenAI, OpenRouter, Ollama, Google, or Cloudflare envelopes."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("data", "models", "result", "items"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [item for item in candidate if isinstance(item, dict)]
    return []


class ModelCatalogSync:
    """Discovers, classifies, persists, and queries 500+ models across cloud aggregators and local runtimes."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        proxy_router: ProxyRouter,
        vault: SecretVault,
        redactor: SecretRedactor,
        audit: AuditLogger,
        registry: ProviderRegistryService,
        quota_ledger: QuotaLedgerService,
    ) -> None:
        self._db = db
        self._proxy_router = proxy_router
        self._vault = vault
        self._redactor = redactor
        self._audit = audit
        self._registry = registry
        self._quota_ledger = quota_ledger
        self._sync_lock = asyncio.Lock()

    async def is_cache_stale(self, *, max_age_hours: float = 6.0) -> bool:
        """Return True if dynamic discovered_models cache has never synced or is older than max_age_hours."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT MAX(last_seen_at) AS latest FROM discovered_models WHERE is_dynamic = 1;"
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None or not row["latest"]:
            return True
        ts_str = str(row["latest"])
        norm = ts_str[:-1] + "+00:00" if ts_str.endswith("Z") else ts_str
        try:
            latest_dt = datetime.fromisoformat(norm)
        except ValueError:
            return True
        if latest_dt.tzinfo is None:
            latest_dt = latest_dt.replace(tzinfo=UTC)
        return (datetime.now(tz=UTC) - latest_dt) >= timedelta(hours=max_age_hours)

    async def maybe_sync_if_stale(self, *, max_age_hours: float = 6.0) -> CatalogSyncResponse | None:
        """Run background catalog discovery on gateway boot when cache is older than 6 hours."""
        try:
            if not await self.is_cache_stale(max_age_hours=max_age_hours):
                return None
            return await self.sync_catalog()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Background catalog sync skipped cleanly: %s",
                self._redactor.redact(str(exc)),
                extra={"event": "catalog_boot_sync_warn"},
            )
            return None

    async def _resolve_first_usable_key(self, provider_id: str, fallback_ref: str | None) -> str | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT secret_ref, state FROM provider_key_pool WHERE provider_id = ? ORDER BY slot_index ASC;",
                (provider_id,),
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        for r in rows:
            if str(r["state"]) == CircuitState.OPEN.value:
                continue
            try:
                val = self._vault.get_secret(str(r["secret_ref"]))
                if val:
                    return val
            except Exception:
                continue

        # Fallback to any configured key in pool or primary secret_ref
        for r in rows:
            try:
                val = self._vault.get_secret(str(r["secret_ref"]))
                if val:
                    return val
            except Exception:
                continue

        if fallback_ref:
            try:
                return self._vault.get_secret(fallback_ref)
            except Exception:
                return None
        return None

    async def _upsert_classified_models(
        self,
        provider_id: str,
        specs: list[ClassifiedModelSpec],
    ) -> tuple[int, int]:
        """Persist classified models into both discovered_models and canonical models table."""
        if not specs:
            return 0, 0

        now_iso = utc_now_iso()
        all_categories_json = json.dumps(list(range(1, 26)))
        free_count = 0

        conn = await self._db.open_connection()
        try:
            for spec in specs:
                model_id = f"{provider_id}/{spec.model_slug}"
                if spec.is_free:
                    free_count += 1

                modalities = ["text", "code"]
                if spec.supports_tools:
                    modalities.append("tool_use")
                if spec.supports_vision:
                    modalities.append("vision")
                if spec.quality_rank >= 85:
                    modalities.append("reasoning")

                role_tags: list[str] = ["dynamic_catalog"]
                if spec.is_free:
                    role_tags.append("free_tier")
                if spec.quality_rank >= 82:
                    role_tags.append("flagship_reasoning")

                latency_cls = (
                    "slow_reasoning"
                    if spec.quality_rank >= 88 and ("r1" in spec.model_slug.lower() or "o3" in spec.model_slug.lower())
                    else ("fast" if spec.quality_rank <= 60 else "balanced")
                )
                currency = "NONE" if spec.is_free else "USD"
                billing_unit = "subscription_included" if (spec.is_free and spec.cost_tier == CostTier.LOCAL_FREE) else "per_1m_tokens"

                await conn.execute(
                    """
                    INSERT INTO models (
                        id, provider_id, model_slug, display_name, cost_tier,
                        modalities_json, context_window, max_output_tokens, currency,
                        billing_unit, input_price, output_price, unit_price,
                        role_tags_json, native_language, origin_country,
                        supported_categories_json, latency_class, enabled
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 8192, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(id) DO UPDATE SET
                        display_name = excluded.display_name,
                        cost_tier = excluded.cost_tier,
                        modalities_json = excluded.modalities_json,
                        context_window = excluded.context_window,
                        currency = excluded.currency,
                        input_price = excluded.input_price,
                        output_price = excluded.output_price,
                        origin_country = excluded.origin_country;
                    """,
                    (
                        model_id,
                        provider_id,
                        spec.model_slug,
                        spec.display_name,
                        spec.cost_tier.value,
                        json.dumps(modalities, ensure_ascii=False),
                        spec.context_length,
                        currency,
                        billing_unit,
                        spec.input_price_per_1m,
                        spec.output_price_per_1m,
                        json.dumps(role_tags, ensure_ascii=False),
                        "ru" if spec.origin_country == "RU" else None,
                        spec.origin_country,
                        all_categories_json,
                        latency_cls,
                    ),
                )

                await conn.execute(
                    """
                    INSERT INTO discovered_models (
                        id, provider_id, model_slug, display_name, tier, is_free,
                        context_length, supports_tools, supports_vision, origin_country,
                        avg_ttft_ms, health_score, quality_rank, is_dynamic, last_seen_at, enabled
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 1.0, ?, 1, ?, 1)
                    ON CONFLICT(id) DO UPDATE SET
                        display_name = excluded.display_name,
                        tier = excluded.tier,
                        is_free = excluded.is_free,
                        context_length = excluded.context_length,
                        supports_tools = excluded.supports_tools,
                        supports_vision = excluded.supports_vision,
                        origin_country = excluded.origin_country,
                        quality_rank = excluded.quality_rank,
                        is_dynamic = 1,
                        last_seen_at = excluded.last_seen_at;
                    """,
                    (
                        model_id,
                        provider_id,
                        spec.model_slug,
                        spec.display_name,
                        spec.tier,
                        1 if spec.is_free else 0,
                        spec.context_length,
                        1 if spec.supports_tools else 0,
                        1 if spec.supports_vision else 0,
                        spec.origin_country,
                        spec.quality_rank,
                        now_iso,
                    ),
                )

            await conn.commit()
        finally:
            await conn.close()

        return len(specs), free_count

    async def _scan_single_provider(self, prov_row: dict[str, Any]) -> ProviderCatalogSyncResult:
        pid = str(prov_row["id"])
        contour = str(prov_row["contour"])
        origin = prov_row.get("origin_country")
        force_free = bool(prov_row.get("is_free_tier", 0))
        is_custom = bool(prov_row.get("is_custom", 0))

        if pid in _SKIP_LIVE_MODELS_SCAN or contour not in {
            Contour.DIRECT_API.value,
            Contour.LOCAL_RUNTIME.value,
        }:
            return ProviderCatalogSyncResult(
                provider_id=pid,
                ok=True,
                discovered_count=0,
                free_count=0,
                detail="Static/pipeline contour",
            )

        bearer: str | None = None
        if contour == Contour.DIRECT_API.value:
            bearer = await self._resolve_first_usable_key(pid, prov_row.get("secret_ref"))
            if not bearer and pid not in _PUBLIC_CATALOG_PROVIDERS and not is_custom:
                return ProviderCatalogSyncResult(
                    provider_id=pid,
                    ok=False,
                    discovered_count=0,
                    free_count=0,
                    detail="Skipped: API key not configured",
                )

        try:
            clients = await self._proxy_router.get_clients_for_provider(pid, timeout_sec=10.0)
        except ProxyConfigError as exc:
            return ProviderCatalogSyncResult(
                provider_id=pid,
                ok=False,
                detail=self._redactor.redact(str(exc)),
            )

        client = clients[0].client
        headers: dict[str, str] = {"Accept": "application/json"}
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"

        candidate_urls: list[str] = []
        if contour == Contour.LOCAL_RUNTIME.value:
            ep = str(prov_row.get("runtime_endpoint") or prov_row.get("base_url") or "").rstrip("/")
            if not ep:
                return ProviderCatalogSyncResult(provider_id=pid, ok=False, detail="Missing runtime_endpoint")
            if "11434" in ep or "ollama" in pid:
                candidate_urls = [f"{ep}/api/tags", f"{ep}/v1/models"]
            else:
                candidate_urls = [f"{ep}/v1/models", f"{ep}/models", f"{ep}/api/tags"]
        else:
            base = str(prov_row.get("base_url") or "").rstrip("/")
            if not base:
                return ProviderCatalogSyncResult(provider_id=pid, ok=False, detail="Missing base_url")
            candidate_urls = [f"{base}/models"]
            if not base.endswith("/v1"):
                candidate_urls.append(f"{base}/v1/models")

        last_err = "No models endpoint responded"
        raw_items: list[dict[str, Any]] = []
        responded_ok = False

        for url in candidate_urls:
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 404:
                    last_err = f"HTTP 404 at {url}"
                    continue
                if resp.status_code >= 400:
                    body = self._redactor.redact(resp.text[:240])
                    last_err = f"HTTP {resp.status_code}: {body}"
                    continue
                payload = resp.json()
                raw_items = extract_raw_models_list(payload)
                responded_ok = True
                break
            except Exception as exc:
                last_err = self._redactor.redact(f"{type(exc).__name__}: {exc}")

        if not responded_ok:
            return ProviderCatalogSyncResult(
                provider_id=pid,
                ok=False,
                discovered_count=0,
                free_count=0,
                detail=last_err,
            )

        specs: list[ClassifiedModelSpec] = []
        seen_slugs: set[str] = set()
        for item in raw_items:
            spec = classify_discovered_model(
                item,
                provider_id=pid,
                provider_contour=contour,
                provider_origin=origin,
                force_free_tier=force_free,
            )
            if spec is None or spec.model_slug in seen_slugs:
                continue
            seen_slugs.add(spec.model_slug)
            specs.append(spec)

        total_upserted, free_upserted = await self._upsert_classified_models(pid, specs)
        return ProviderCatalogSyncResult(
            provider_id=pid,
            ok=True,
            discovered_count=total_upserted,
            free_count=free_upserted,
            detail=f"Synced {total_upserted} models ({free_upserted} free)",
        )

    async def sync_catalog(self, *, provider_id: str | None = None) -> CatalogSyncResponse:
        """Scan /v1/models and native endpoints across active providers and update discovered_models."""
        async with self._sync_lock:
            conn = await self._db.open_connection()
            try:
                if provider_id:
                    cur = await conn.execute("SELECT * FROM providers WHERE id = ?;", (provider_id,))
                else:
                    cur = await conn.execute("SELECT * FROM providers WHERE enabled = 1 ORDER BY id;")
                prov_rows = [dict(r) for r in await cur.fetchall()]
                await cur.close()
            finally:
                await conn.close()

            sem = asyncio.Semaphore(6)

            async def _run_one(pr: dict[str, Any]) -> ProviderCatalogSyncResult:
                async with sem:
                    return await self._scan_single_provider(pr)

            results = await asyncio.gather(*(_run_one(pr) for pr in prov_rows))
            meaningful = [r for r in results if r.detail != "Static/pipeline contour"]
            synced_providers = sum(1 for r in meaningful if r.ok)
            failed_providers = sum(1 for r in meaningful if not r.ok and not r.detail.startswith("Skipped:"))
            total_disc = sum(r.discovered_count for r in meaningful)
            free_disc = sum(r.free_count for r in meaningful)
            synced_at = utc_now_iso()

            summary = await self.list_catalog(limit=1, offset=0)
            await self._audit.log_event(
                event_type="MODEL_CATALOG_SYNCED",
                actor="catalog_sync",
                severity=AuditSeverity.INFO,
                target_type="catalog",
                target_id=provider_id or "all",
                payload={
                    "synced_providers": synced_providers,
                    "failed_providers": failed_providers,
                    "discovered_in_run": total_disc,
                    "free_in_run": free_disc,
                    "total_catalog_models": summary.total_catalog_models,
                    "available_free_models": summary.available_free_models,
                },
            )

            return CatalogSyncResponse(
                synced_providers=synced_providers,
                failed_providers=failed_providers,
                total_discovered=summary.total_catalog_models,
                free_discovered=free_disc,
                available_free_models=summary.available_free_models,
                available_free_tokens_pool=summary.available_free_tokens_pool,
                provider_results=meaningful,
                synced_at=synced_at,
            )

    async def list_catalog(
        self,
        *,
        only_free: bool = False,
        provider_id: str | None = None,
        tier: DiscoveredModelTier | None = None,
        search: str | None = None,
        min_context: int | None = None,
        enabled_only: bool = False,
        limit: int = 500,
        offset: int = 0,
    ) -> CatalogListResponse:
        """Query filtered & paginated discovered_models with free model count and multi-key token pool."""
        where_clauses: list[str] = ["p.id NOT IN ('mock', 'mock_cli')"]
        params: list[Any] = []

        if only_free:
            where_clauses.append("dm.is_free = 1")
        if provider_id:
            where_clauses.append("dm.provider_id = ?")
            params.append(provider_id)
        if tier:
            where_clauses.append("dm.tier = ?")
            params.append(tier)
        if min_context is not None and min_context > 0:
            where_clauses.append("dm.context_length >= ?")
            params.append(int(min_context))
        if enabled_only:
            where_clauses.append("dm.enabled = 1 AND p.enabled = 1")
        if search and search.strip():
            q = f"%{search.strip().lower()}%"
            where_clauses.append(
                "(LOWER(dm.display_name) LIKE ? OR LOWER(dm.model_slug) LIKE ? "
                "OR LOWER(dm.provider_id) LIKE ? OR LOWER(p.display_name) LIKE ?)"
            )
            params.extend([q, q, q, q])

        where_sql = " AND ".join(where_clauses)

        conn = await self._db.open_connection()
        try:
            cnt_cur = await conn.execute(
                f"""
                SELECT COUNT(*)
                FROM discovered_models dm
                JOIN providers p ON p.id = dm.provider_id
                WHERE {where_sql};
                """,
                tuple(params),
            )
            total_matching = int((await cnt_cur.fetchone() or [0])[0])
            await cnt_cur.close()

            stats_cur = await conn.execute(
                """
                SELECT
                    COUNT(*) AS total_models,
                    COALESCE(SUM(CASE WHEN dm.is_free = 1 AND dm.enabled = 1 AND p.enabled = 1 THEN 1 ELSE 0 END), 0) AS free_models,
                    MAX(CASE WHEN dm.is_dynamic = 1 THEN dm.last_seen_at ELSE NULL END) AS last_sync
                FROM discovered_models dm
                JOIN providers p ON p.id = dm.provider_id
                WHERE p.id NOT IN ('mock', 'mock_cli');
                """
            )
            stats_row = await stats_cur.fetchone()
            await stats_cur.close()

            total_catalog = int(stats_row["total_models"] or 0) if stats_row else 0
            avail_free_models = int(stats_row["free_models"] or 0) if stats_row else 0
            last_synced_at = str(stats_row["last_sync"]) if (stats_row and stats_row["last_sync"]) else None

            list_cur = await conn.execute(
                f"""
                SELECT dm.*, p.display_name AS provider_display_name
                FROM discovered_models dm
                JOIN providers p ON p.id = dm.provider_id
                WHERE {where_sql}
                ORDER BY dm.enabled DESC, dm.is_free DESC, dm.quality_rank DESC,
                         dm.health_score DESC, CASE WHEN dm.avg_ttft_ms > 0 THEN dm.avg_ttft_ms ELSE 999999 END ASC,
                         dm.id ASC
                LIMIT ? OFFSET ?;
                """,
                (*params, max(1, int(limit)), max(0, int(offset))),
            )
            rows = list(await list_cur.fetchall())
            await list_cur.close()
        finally:
            await conn.close()

        items = [
            DiscoveredModelItem(
                id=str(r["id"]),
                provider_id=str(r["provider_id"]),
                provider_display_name=str(r["provider_display_name"] or r["provider_id"]),
                model_slug=str(r["model_slug"]),
                display_name=str(r["display_name"]),
                tier=cast("DiscoveredModelTier", str(r["tier"])),
                is_free=bool(r["is_free"]),
                context_length=int(r["context_length"]),
                supports_tools=bool(r["supports_tools"]),
                supports_vision=bool(r["supports_vision"]),
                origin_country=cast("OriginCountryCode", str(r["origin_country"])),
                avg_ttft_ms=round(float(r["avg_ttft_ms"] or 0.0), 2),
                health_score=round(float(r["health_score"] if r["health_score"] is not None else 1.0), 4),
                quality_rank=int(r["quality_rank"] if r["quality_rank"] is not None else 50),
                last_seen_at=str(r["last_seen_at"]),
                enabled=bool(r["enabled"]),
            )
            for r in rows
        ]

        free_tokens_pool = await self._quota_ledger.compute_available_free_tokens_pool()
        return CatalogListResponse(
            items=items,
            total=total_matching,
            total_catalog_models=total_catalog,
            available_free_models=avail_free_models,
            available_free_tokens_pool=free_tokens_pool,
            limit=limit,
            offset=offset,
            last_synced_at=last_synced_at,
        )

    async def set_model_enabled(self, model_id: str, enabled: bool) -> DiscoveredModelItem | None:
        """Toggle a model's enabled flag in both discovered_models and canonical models table."""
        flag = 1 if enabled else 0
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "UPDATE discovered_models SET enabled = ? WHERE id = ?;",
                (flag, model_id),
            )
            updated = cur.rowcount
            await cur.close()
            await conn.execute("UPDATE models SET enabled = ? WHERE id = ?;", (flag, model_id))
            await conn.commit()
            if updated == 0:
                return None

            sel_cur = await conn.execute(
                """
                SELECT dm.*, p.display_name AS provider_display_name
                FROM discovered_models dm
                JOIN providers p ON p.id = dm.provider_id
                WHERE dm.id = ?;
                """,
                (model_id,),
            )
            r = await sel_cur.fetchone()
            await sel_cur.close()
        finally:
            await conn.close()

        if r is None:
            return None
        return DiscoveredModelItem(
            id=str(r["id"]),
            provider_id=str(r["provider_id"]),
            provider_display_name=str(r["provider_display_name"] or r["provider_id"]),
            model_slug=str(r["model_slug"]),
            display_name=str(r["display_name"]),
            tier=cast("DiscoveredModelTier", str(r["tier"])),
            is_free=bool(r["is_free"]),
            context_length=int(r["context_length"]),
            supports_tools=bool(r["supports_tools"]),
            supports_vision=bool(r["supports_vision"]),
            origin_country=cast("OriginCountryCode", str(r["origin_country"])),
            avg_ttft_ms=round(float(r["avg_ttft_ms"] or 0.0), 2),
            health_score=round(float(r["health_score"] if r["health_score"] is not None else 1.0), 4),
            quality_rank=int(r["quality_rank"] if r["quality_rank"] is not None else 50),
            last_seen_at=str(r["last_seen_at"]),
            enabled=bool(r["enabled"]),
        )

    async def record_model_telemetry(
        self,
        model_id: str,
        *,
        ttft_ms: float | None,
        success: bool,
    ) -> None:
        """Update live avg_ttft_ms (EMA) and health_score (0.0..1.0) after each real completion attempt."""
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT avg_ttft_ms, health_score FROM discovered_models WHERE id = ?;",
                (model_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return

            prev_ttft = float(row["avg_ttft_ms"] or 0.0)
            prev_health = float(row["health_score"] if row["health_score"] is not None else 1.0)

            if success:
                new_health = min(1.0, round(prev_health * 0.85 + 0.15, 4))
                if ttft_ms is not None and ttft_ms > 0:
                    new_ttft = (
                        round(ttft_ms, 2)
                        if prev_ttft <= 0
                        else round(prev_ttft * 0.7 + ttft_ms * 0.3, 2)
                    )
                else:
                    new_ttft = prev_ttft
            else:
                new_health = max(0.05, round(prev_health * 0.70, 4))
                new_ttft = prev_ttft

            await conn.execute(
                """
                UPDATE discovered_models
                SET avg_ttft_ms = ?, health_score = ?, last_seen_at = ?
                WHERE id = ?;
                """,
                (new_ttft, new_health, now_iso, model_id),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def ingest_custom_provider(
        self,
        req: CustomProviderIngestRequest,
    ) -> CustomProviderIngestResponse:
        """1-click Auto-Ingest of any OpenAI-compatible URL with Multi-Key Pool and immediate router activation."""
        raw_url = req.base_url.strip().rstrip("/")
        parsed = urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url must be a valid http:// or https:// URL.")

        cleaned_keys = ProviderRegistryService._normalize_key_list(req.api_keys)
        for sec in cleaned_keys:
            self._redactor.register_secret(sec, hint="custom_ingest_key")

        provider_id = _slugify_provider_id(req.name, raw_url)
        default_origin: OriginCountryCode = req.origin_country or (
            "LOCAL"
            if parsed.hostname in {"127.0.0.1", "localhost", "::1"}
            else "US"
        )

        probe_client = self._proxy_router._make_httpx_client(proxy_url=None, timeout_sec=12.0)
        try:
            headers: dict[str, str] = {"Accept": "application/json"}
            if cleaned_keys:
                headers["Authorization"] = f"Bearer {cleaned_keys[0]}"

            candidate_bases = [raw_url]
            if not raw_url.endswith("/v1"):
                candidate_bases.append(f"{raw_url}/v1")

            resolved_base_url = raw_url
            raw_models: list[dict[str, Any]] = []
            probe_ok = False
            last_probe_err = "Failed to connect to /models"

            for cand_base in candidate_bases:
                probe_url = f"{cand_base}/models"
                try:
                    resp = await probe_client.get(probe_url, headers=headers)
                except Exception as exc:
                    last_probe_err = self._redactor.redact(f"{type(exc).__name__}: {exc}")
                    continue

                if resp.status_code == 404 and cand_base != candidate_bases[-1]:
                    continue
                if resp.status_code >= 400:
                    safe_body = self._redactor.redact(resp.text[:300])
                    raise RuntimeError(
                        f"GET {probe_url} failed with HTTP {resp.status_code}: {safe_body}"
                    )
                payload = resp.json()
                raw_models = extract_raw_models_list(payload)
                resolved_base_url = cand_base
                probe_ok = True
                break

            if not probe_ok:
                raise RuntimeError(f"Unable to reach {raw_url}/models: {last_probe_err}")
            if not raw_models:
                raise ValueError(f"Endpoint {resolved_base_url}/models returned 0 models.")
        finally:
            await probe_client.aclose()

        # Persist provider, circuit breaker, quota bucket, and sliding limit profile
        now_iso = utc_now_iso()
        primary_secret_ref = (
            self._vault.build_ref(f"provider:{provider_id}") if cleaned_keys else None
        )
        conn = await self._db.open_connection()
        try:
            # Ensure 'direct' proxy profile exists
            await conn.execute(
                """
                INSERT OR IGNORE INTO proxy_profiles (
                    id, name, proxy_policy, scheme, is_healthy, created_at, updated_at
                ) VALUES ('direct', 'Direct Connection', 'DIRECT', 'none', 1, ?, ?);
                """,
                (now_iso, now_iso),
            )

            await conn.execute(
                """
                INSERT INTO providers (
                    id, display_name, contour, enabled, proxy_policy, proxy_profile_id,
                    origin_country, secret_ref, base_url, health, is_free_tier, is_custom,
                    cli_config_json, handoff_config_json, created_at, updated_at
                ) VALUES (?, ?, ?, 1, ?, 'direct', ?, ?, ?, ?, ?, 1, '{}', '{}', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    display_name = excluded.display_name,
                    enabled = 1,
                    origin_country = excluded.origin_country,
                    secret_ref = COALESCE(excluded.secret_ref, providers.secret_ref),
                    base_url = excluded.base_url,
                    health = 'HEALTHY',
                    is_free_tier = excluded.is_free_tier,
                    is_custom = 1,
                    updated_at = excluded.updated_at;
                """,
                (
                    provider_id,
                    req.name.strip(),
                    Contour.DIRECT_API.value,
                    ProxyPolicy.DIRECT.value,
                    default_origin,
                    primary_secret_ref,
                    resolved_base_url,
                    ProviderHealth.HEALTHY.value,
                    1 if req.is_free_tier else 0,
                    now_iso,
                    now_iso,
                ),
            )

            await conn.execute(
                """
                INSERT INTO circuit_breakers (
                    id, provider_id, model_id, state, failure_count,
                    failure_threshold, consecutive_successes, geo_blocked, updated_at
                ) VALUES (?, ?, NULL, 'CLOSED', 0, 3, 0, 0, ?)
                ON CONFLICT(id) DO UPDATE SET
                    state = 'CLOSED',
                    failure_count = 0,
                    cooldown_until = NULL,
                    last_error_code = NULL,
                    last_error_message = NULL,
                    updated_at = excluded.updated_at;
                """,
                (f"cb:{provider_id}", provider_id, now_iso),
            )

            qb_mode = QuotaMode.EXACT_API.value
            qb_currency = "NONE" if req.is_free_tier else "USD"
            await conn.execute(
                """
                INSERT INTO quota_buckets (
                    id, provider_id, model_id, quota_mode, window_name,
                    window_seconds, limit_units, used_units, budget_currency,
                    budget_limit, budget_spent, updated_at
                ) VALUES (?, ?, NULL, ?, 'monthly_budget', 2592000, 0.0, 0.0, ?, 0.0, 0.0, ?)
                ON CONFLICT(id) DO NOTHING;
                """,
                (f"qb:{provider_id}:monthly_budget", provider_id, qb_mode, qb_currency, now_iso),
            )

            await conn.execute(
                """
                INSERT OR IGNORE INTO provider_limit_profiles (
                    provider_id, limit_5h_tokens, limit_7d_tokens, limit_30d_tokens,
                    rpm_limit, rpd_requests, updated_at
                ) VALUES (?, 600000, 4000000, 15000000, 30, 1000, ?);
                """,
                (provider_id, now_iso),
            )
            await conn.commit()
        finally:
            await conn.close()

        # Store Multi-Key Pool secrets in SecretVault
        active_keys_count = 0
        if cleaned_keys:
            keys_res = await self._registry.set_provider_keys(
                provider_id,
                cleaned_keys,
                append=False,
            )
            active_keys_count = keys_res.active_key_count if keys_res else len(cleaned_keys)

        # Classify and import discovered models
        specs: list[ClassifiedModelSpec] = []
        seen_slugs: set[str] = set()
        for raw_m in raw_models:
            spec = classify_discovered_model(
                raw_m,
                provider_id=provider_id,
                provider_contour=Contour.DIRECT_API.value,
                provider_origin=req.origin_country,
                force_free_tier=req.is_free_tier,
            )
            if spec is None or spec.model_slug in seen_slugs:
                continue
            seen_slugs.add(spec.model_slug)
            specs.append(spec)

        imported_count, free_count = await self._upsert_classified_models(provider_id, specs)

        await self._audit.log_event(
            event_type="CUSTOM_PROVIDER_INGESTED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="provider",
            target_id=provider_id,
            payload={
                "name": req.name.strip(),
                "base_url": resolved_base_url,
                "is_free_tier": req.is_free_tier,
                "keys_count": len(cleaned_keys),
                "imported_models_count": imported_count,
                "free_models_count": free_count,
            },
        )

        provider_status = await self._registry.get_provider(provider_id)
        assert provider_status is not None
        cat_page = await self.list_catalog(provider_id=provider_id, limit=500, offset=0)

        return CustomProviderIngestResponse(
            provider=provider_status,
            imported_models_count=imported_count,
            free_models_count=free_count,
            active_keys_count=active_keys_count,
            discovered_models=cat_page.items,
        )
