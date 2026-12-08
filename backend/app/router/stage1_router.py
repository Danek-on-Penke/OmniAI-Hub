"""Stage 3 deterministic Rule Engine with 25-cat TriageEngine, context-window gate, and fallback candidates."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

from app.core.database import DatabaseManager
from app.core.models import (
    BlockId,
    CategoryRoutingRule,
    ChatPromptRequest,
    Contour,
    CostPreference,
    CostTier,
    ObsidianRefItem,
    Project,
    ProviderHealth,
    ProviderModel,
    ProviderStatus,
    ProxyPolicy,
    RoutingMatrixConfig,
    RoutingReceipt,
    SkillHeader,
    TriageOutput,
    TriageSource,
    utc_now_iso,
)
from app.memory.embeddings import estimate_tokens
from app.network.geo_drift import GeoDriftChecker
from app.providers.circuit_breaker import CircuitBreakerService
from app.providers.quota_ledger import QuotaLedgerService
from app.providers.registry import ProviderRegistryService
from app.router.triage_engine import (
    LlmTriageCallable,
    TriageAssessment,
    TriageEngine,
    heuristic_classify_prompt_full,
)

if TYPE_CHECKING:
    from app.projects.project_service import ProjectService
    from app.skills.skill_loader import SkillLoaderService


class RouteExhaustedError(RuntimeError):
    """Raised when all candidate routes fail eligibility gates."""

    def __init__(self, message: str, reasons: list[str]) -> None:
        super().__init__(message)
        self.message = message
        self.reasons = reasons


_PIPELINE_ONLY_LOCAL_RUNTIMES = frozenset(
    {"comfyui_local", "f5_tts_local", "gigaam_whisper_local", "slidev_marp_local"}
)


@dataclass(slots=True)
class SelectedRoute:
    provider: ProviderStatus
    model: ProviderModel
    triage: TriageOutput
    triage_source: TriageSource
    triage_latency_ms: int
    egress_country: str | None
    decision_reason: str
    escalation_targets: list[str]
    required_contours: list[str] = field(default_factory=list)
    escalation_recommended: bool = False
    fallback_used: bool = False
    fallback_reason: str | None = None


def heuristic_classify_prompt(
    prompt: str,
    matrix: RoutingMatrixConfig,
) -> tuple[TriageOutput, CategoryRoutingRule]:
    """Deterministic <5ms 25-category classifier conforming to triage-output.schema.json."""
    return heuristic_classify_prompt_full(prompt=prompt, matrix=matrix)


class Stage1Router:
    """Evaluates Triage Engine + deterministic Rule Engine candidate chains across safety/quota/CB/context gates."""

    _OFFLINE_PING_TTL_SEC = 15.0

    def __init__(
        self,
        db: DatabaseManager,
        registry: ProviderRegistryService,
        circuit_breaker: CircuitBreakerService,
        quota_ledger: QuotaLedgerService,
        geo_checker: GeoDriftChecker,
        matrix: RoutingMatrixConfig,
        *,
        enable_mock: bool = False,
        skill_loader: SkillLoaderService | None = None,
        project_service: ProjectService | None = None,
        llm_triage_caller: LlmTriageCallable | None = None,
    ) -> None:
        self._db = db
        self._registry = registry
        self._cb = circuit_breaker
        self._quota = quota_ledger
        self._geo = geo_checker
        self._matrix = matrix
        self._enable_mock = enable_mock
        self._skill_loader = skill_loader
        self._project_service = project_service
        self._custom_llm_caller = llm_triage_caller
        self._offline_runtime_until: dict[str, float] = {}
        self._triage_engine = TriageEngine(
            repo_root=db.schema_sql_path.parent.parent,
            matrix=matrix,
            llm_caller=llm_triage_caller if llm_triage_caller is not None else self._invoke_live_triage_llm,
        )

    async def _invoke_live_triage_llm(
        self,
        model_ref: str,
        triage_prompt: str,
        timeout_ms: int,
    ) -> str:
        """Invoke a configured fast LLM / local Ollama adapter for JSON triage under bounded timeout."""
        pid, slug = model_ref.split("/", 1) if "/" in model_ref else (model_ref, "")
        providers = await self._registry.list_providers()
        provider = next((p for p in providers if p.id == pid and p.enabled), None)
        if provider is None:
            raise RuntimeError(f"Triage provider {pid!r} unavailable")
        model = next(
            (m for m in provider.models if m.enabled and (not slug or m.model_slug == slug or m.id == model_ref)),
            None,
        )
        if model is None:
            raise RuntimeError(f"Triage model {model_ref!r} unavailable")
        adapter = self._registry.resolve_adapter(provider)
        if adapter is None:
            raise RuntimeError(f"No adapter for triage provider {pid!r}")

        chunks: list[str] = []
        messages = [
            {
                "role": "system",
                "content": (
                    "You are OmniAI Hub Triage Classifier. Respond ONLY with a single valid JSON object "
                    "matching triage-output.schema.json (no markdown prose)."
                ),
            },
            {"role": "user", "content": triage_prompt},
        ]
        async for chunk in adapter.stream_chat(
            provider=provider,
            model_slug=model.model_slug,
            messages=messages,
            timeout_sec=max(0.2, timeout_ms / 1000.0),
        ):
            if chunk.delta_text:
                chunks.append(chunk.delta_text)
        return "".join(chunks)

    async def _select_live_triage_model_ref(self, providers: list[ProviderStatus]) -> str | None:
        """Pick primary or fallback triage model ONLY if fast & genuinely reachable without blocking."""
        provider_map = {p.id: p for p in providers}
        candidates = [
            self._matrix.triage_config.primary_triage_model_id,
            self._matrix.triage_config.fallback_triage_model_id,
        ]
        for ref in candidates:
            if not ref or "/" not in ref:
                continue
            pid, _slug = ref.split("/", 1)
            provider = provider_map.get(pid)
            if provider is None or not provider.enabled:
                continue
            if provider.contour not in {Contour.DIRECT_API, Contour.LOCAL_RUNTIME}:
                continue
            if provider.contour == Contour.DIRECT_API:
                if provider.id == "mock" or not provider.has_secret:
                    continue
                if provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY:
                    geo = await self._geo.ensure_provider_geo_ok(provider.id)
                    if geo is not None and not geo.is_healthy:
                        continue
            if provider.contour == Contour.LOCAL_RUNTIME:
                offline_until = self._offline_runtime_until.get(provider.id, 0.0)
                if time.monotonic() < offline_until:
                    continue
                if provider.health != ProviderHealth.HEALTHY:
                    ping_res = await self._probe_local_runtime(provider.id)
                    if ping_res is None or not ping_res:
                        continue

            cb_ok, _, _ = await self._cb.can_execute(provider.id)
            if not cb_ok:
                continue
            quota_ok, _ = await self._quota.has_available_quota(provider.id)
            if quota_ok:
                return ref
        return None

    async def _probe_local_runtime(self, provider_id: str) -> bool:
        now = time.monotonic()
        if now < self._offline_runtime_until.get(provider_id, 0.0):
            return False
        ping_res = await self._registry.ping_provider(provider_id)
        if ping_res is not None and ping_res.ok:
            self._offline_runtime_until.pop(provider_id, None)
            return True
        self._offline_runtime_until[provider_id] = now + self._OFFLINE_PING_TTL_SEC
        return False

    def _build_candidate_refs(
        self,
        request: ChatPromptRequest,
        triage: TriageOutput,
        rule: CategoryRoutingRule,
    ) -> list[str]:
        if request.explicit_provider_id or request.explicit_model_id:
            if request.explicit_model_id and "/" in request.explicit_model_id:
                return [request.explicit_model_id]
            if request.explicit_provider_id and request.explicit_model_id:
                return [f"{request.explicit_provider_id}/{request.explicit_model_id}"]
            if request.explicit_provider_id:
                return [f"{request.explicit_provider_id}/*"]
            return [f"*/{request.explicit_model_id}"]

        complexity_targets: list[str] = []
        for cr in rule.complexity_rules:
            if cr.min_complexity <= triage.complexity <= cr.max_complexity:
                complexity_targets.extend(cr.preferred_targets)

        text_chat_categories = {1, 3, 4, 5, 6, 7, 8, 14, 18, 19, 20, 21, 22, 23, 25}
        cloud_free_pool = (
            [
                "openrouter/deepseek/deepseek-chat-v3-0324:free",
                "openrouter/meta-llama/llama-3.3-70b-instruct:free",
                "gemini/gemini-2.5-flash-lite",
            ]
            if rule.category_id in text_chat_categories
            else []
        )
        mid_tier_pool = (
            [
                "deepseek/deepseek-v3",
                "deepseek/deepseek-r1",
                "openrouter/mistralai/mistral-large",
                "qwen/qwen-max",
                "openai/gpt-4o-mini",
                "gigachat/GigaChat-Max",
            ]
            if rule.category_id in text_chat_categories
            else []
        )
        flagship_pool = (
            [
                "openrouter/anthropic/claude-sonnet-4",
                "openai/gpt-6-astra",
                "gemini/gemini-2.5-pro",
                "moonshot_kimi/kimi-k3.1-pro",
            ]
            if rule.category_id in text_chat_categories
            else []
        )

        ordered: list[str] = []
        if request.cost_preference == CostPreference.LOCAL_ONLY:
            ordered.extend(
                t
                for t in [*complexity_targets, *rule.free_local_targets, *rule.fallback_chain]
                if t.startswith("ollama_local/") or "local" in t.split("/", 1)[0]
            )
        elif request.cost_preference == CostPreference.ECO_FIRST:
            ordered.extend(cloud_free_pool)
            ordered.extend(rule.free_local_targets)
            ordered.extend(complexity_targets)
            ordered.extend(rule.fallback_chain)
            ordered.extend(mid_tier_pool)
            ordered.extend(rule.top_targets)
        elif request.cost_preference == CostPreference.QUALITY_FIRST:
            ordered.extend(rule.top_targets)
            ordered.extend(rule.escalation_targets)
            ordered.extend(flagship_pool)
            ordered.extend(complexity_targets)
            ordered.extend(rule.fallback_chain)
            ordered.extend(rule.free_local_targets)
        else:
            # BALANCED: automatic tier waterfall matched to complexity (1-2: Free/Eco, 3: Balanced, 4-5: Flagship)
            if triage.complexity <= 2:
                ordered.extend(cloud_free_pool)
                ordered.extend(complexity_targets)
                ordered.extend(rule.free_local_targets)
                ordered.extend(rule.fallback_chain)
                ordered.extend(mid_tier_pool)
                ordered.extend(rule.top_targets)
            elif triage.complexity == 3:
                ordered.extend(complexity_targets)
                ordered.extend(mid_tier_pool)
                ordered.extend(rule.fallback_chain)
                ordered.extend(cloud_free_pool)
                ordered.extend(rule.free_local_targets)
                ordered.extend(rule.top_targets)
                ordered.extend(flagship_pool)
            else:
                ordered.extend(complexity_targets)
                ordered.extend(rule.top_targets)
                ordered.extend(rule.escalation_targets)
                ordered.extend(flagship_pool)
                ordered.extend(rule.fallback_chain)
                ordered.extend(mid_tier_pool)
                ordered.extend(cloud_free_pool)
                ordered.extend(rule.free_local_targets)

        if self._enable_mock and request.cost_preference != CostPreference.LOCAL_ONLY:
            if request.cost_preference == CostPreference.QUALITY_FIRST or (
                request.cost_preference == CostPreference.BALANCED and triage.complexity >= 4
            ):
                ordered.extend(["mock/mock-reasoning", "mock/mock-fast"])
            else:
                ordered.extend(["mock/mock-fast", "mock/mock-reasoning"])

        seen: set[str] = set()
        deduped: list[str] = []
        for item in ordered:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    @staticmethod
    def _sort_refs_by_complexity_tier(
        refs: list[str],
        provider_map: dict[str, ProviderStatus],
        complexity: int,
    ) -> list[str]:
        """In BALANCED auto-routing, stably group models by cost_tier for the prompt complexity."""
        if complexity <= 2:
            tier_rank = {
                CostTier.LOCAL_FREE: 0,
                CostTier.CHEAP_API: 1,
                CostTier.SUBSCRIPTION: 2,
                CostTier.FLAGSHIP_API: 3,
            }
        elif complexity == 3:
            tier_rank = {
                CostTier.CHEAP_API: 0,
                CostTier.SUBSCRIPTION: 1,
                CostTier.LOCAL_FREE: 2,
                CostTier.FLAGSHIP_API: 3,
            }
        else:
            tier_rank = {
                CostTier.FLAGSHIP_API: 0,
                CostTier.SUBSCRIPTION: 1,
                CostTier.CHEAP_API: 2,
                CostTier.LOCAL_FREE: 3,
            }

        def _ref_key(ref: str) -> int:
            pid, slug = ref.split("/", 1) if "/" in ref else (ref, "*")
            if pid == "mock":
                return 99
            prov = provider_map.get(pid)
            if prov is None:
                return 50
            for m in prov.models:
                if m.model_slug == slug or m.id == ref:
                    return tier_rank.get(m.cost_tier, 10)
            return 20

        return sorted(refs, key=_ref_key)

    async def select_candidate_routes(
        self,
        request: ChatPromptRequest,
        *,
        extra_context_tokens: int = 0,
        max_candidates: int = 10,
    ) -> tuple[TriageAssessment, list[SelectedRoute], list[str]]:
        """Classify prompt and resolve ordered list of eligible fallback-ready routes."""
        providers = await self._registry.list_providers()
        provider_map = {p.id: p for p in providers}
        contours_map = {p.id: p.contour.value for p in providers}

        skill_headers: list[SkillHeader] = []
        if self._skill_loader is not None:
            skill_headers = await self._skill_loader.sync_and_list_headers()

        active_project: Project | None = None
        if self._project_service is not None:
            active_project = (
                await self._project_service.get_project(request.project_id)
                if request.project_id
                else await self._project_service.get_active_project()
            )

        triage_model_ref: str | None = None
        if not (request.explicit_provider_id or request.explicit_model_id):
            if self._custom_llm_caller is None:
                triage_model_ref = await self._select_live_triage_model_ref(providers)
            else:
                triage_model_ref = self._matrix.triage_config.primary_triage_model_id

        assessment = await self._triage_engine.classify(
            request=request,
            skill_headers=skill_headers,
            active_project=active_project,
            provider_contours_map=contours_map,
            triage_model_ref=triage_model_ref,
        )

        triage = assessment.triage
        rule = assessment.rule
        explicit_pinned = bool(request.explicit_provider_id or request.explicit_model_id)
        candidate_refs = self._build_candidate_refs(request, triage, rule)
        if not explicit_pinned and request.cost_preference == CostPreference.BALANCED:
            candidate_refs = self._sort_refs_by_complexity_tier(
                candidate_refs,
                provider_map,
                triage.complexity,
            )
        estimated_input_tokens = estimate_tokens(request.prompt) + max(0, extra_context_tokens)

        rejection_reasons: list[str] = []
        eligible: list[SelectedRoute] = []
        seen_model_ids: set[str] = set()

        for ref in candidate_refs:
            pid_part, slug_part = ref.split("/", 1) if "/" in ref else (ref, "*")
            matching_providers = (
                list(provider_map.values())
                if pid_part == "*"
                else ([provider_map[pid_part]] if pid_part in provider_map else [])
            )
            if not matching_providers:
                rejection_reasons.append(f"{ref}: provider not found")
                continue

            for provider in matching_providers:
                if not provider.enabled:
                    rejection_reasons.append(f"{provider.id}: disabled")
                    continue
                if provider.contour not in {Contour.DIRECT_API, Contour.LOCAL_RUNTIME}:
                    rejection_reasons.append(f"{provider.id}: contour {provider.contour.value} requires later stage")
                    continue

                if slug_part == "*":
                    matched_models = [m for m in provider.models if m.enabled]
                else:
                    matched_models = [
                        m for m in provider.models if m.enabled and (m.model_slug == slug_part or m.id == ref)
                    ]
                if not matched_models:
                    rejection_reasons.append(f"{ref}: model not found or disabled")
                    continue

                # Gate 1: Circuit Breaker
                cb_ok, cb_state, cb_reason = await self._cb.can_execute(provider.id)
                if not cb_ok:
                    rejection_reasons.append(f"{provider.id}: circuit {cb_state.value} ({cb_reason})")
                    continue

                # Gate 2: Quotas
                quota_ok, quota_reason = await self._quota.has_available_quota(provider.id)
                if not quota_ok:
                    rejection_reasons.append(f"{provider.id}: {quota_reason}")
                    continue

                # Gate 3: Secret present for Contour A (except mock)
                if provider.contour == Contour.DIRECT_API and provider.id != "mock" and not provider.has_secret:
                    rejection_reasons.append(f"{provider.id}: API key not configured")
                    continue

                # Gate 4: Geo-Drift pre-flight for STATIC_PINNED_PROXY
                egress_country: str | None = provider.geo_pin_country
                if provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY:
                    geo_res = await self._geo.ensure_provider_geo_ok(provider.id)
                    if geo_res is not None and not geo_res.is_healthy:
                        rejection_reasons.append(f"{provider.id}: GEO_BLOCKED ({geo_res.detail})")
                        continue
                    if geo_res is not None and geo_res.actual_country:
                        egress_country = geo_res.actual_country

                # Gate 5: In auto mode, skip Stage 5 pipeline-only runtimes and probe local LLM runtime
                if not explicit_pinned and provider.contour == Contour.LOCAL_RUNTIME:
                    if provider.id in _PIPELINE_ONLY_LOCAL_RUNTIMES:
                        rejection_reasons.append(f"{provider.id}: requires Stage 5 specialized pipeline")
                        continue
                    local_ok = await self._probe_local_runtime(provider.id)
                    if not local_ok:
                        rejection_reasons.append(f"{provider.id}: local runtime unavailable")
                        continue

                for model in matched_models:
                    if model.id in seen_model_ids:
                        continue
                    if not explicit_pinned and "text" not in model.modalities and "code" not in model.modalities:
                        rejection_reasons.append(f"{model.id}: missing text/chat modality")
                        continue
                    # Gate 6: Context window sufficiency
                    if model.context_window < estimated_input_tokens + 256:
                        rejection_reasons.append(
                            f"{model.id}: context window {model.context_window} too small for ~{estimated_input_tokens} tokens"
                        )
                        continue

                    seen_model_ids.add(model.id)
                    if explicit_pinned:
                        reason = f"Explicit selection: {provider.display_name} ({model.model_slug}) via {provider.proxy_policy.value}"
                    else:
                        reason = (
                            f"Category #{rule.category_id} ({rule.category_slug}, c={triage.complexity}) -> {model.id} "
                            f"({model.cost_tier.value}, {provider.proxy_policy.value}, {assessment.triage_source.value})"
                        )
                        if rejection_reasons:
                            meaningful = [
                                r
                                for r in rejection_reasons
                                if "API key not configured" not in r
                                and "local runtime unavailable" not in r
                                and "requires later stage" not in r
                            ]
                            other = [
                                r
                                for r in rejection_reasons
                                if r not in meaningful
                            ]
                            shown_skips = [*dict.fromkeys([*meaningful, *other])][:4]
                            reason += f"; skipped: {'; '.join(shown_skips)}"

                    escalations = list(rule.escalation_targets[:3])
                    if (
                        self._enable_mock
                        and "mock/mock-reasoning" not in escalations
                        and model.id != "mock/mock-reasoning"
                    ):
                        escalations.append("mock/mock-reasoning")

                    eligible.append(
                        SelectedRoute(
                            provider=provider,
                            model=model,
                            triage=triage,
                            triage_source=assessment.triage_source,
                            triage_latency_ms=assessment.triage_latency_ms,
                            egress_country=egress_country,
                            decision_reason=reason,
                            escalation_targets=escalations,
                            required_contours=list(assessment.required_contours),
                            escalation_recommended=assessment.escalation_recommended,
                        )
                    )
                    if len(eligible) >= max_candidates:
                        return assessment, eligible, rejection_reasons

        if not eligible:
            raise RouteExhaustedError(
                "No eligible provider/model passed routing gates.",
                reasons=rejection_reasons or ["No matching candidates"],
            )
        return assessment, eligible, rejection_reasons

    async def preview_route(
        self,
        request: ChatPromptRequest,
        *,
        extra_context_tokens: int = 0,
    ) -> tuple[TriageOutput, SelectedRoute]:
        assessment, eligible, _reasons = await self.select_candidate_routes(
            request,
            extra_context_tokens=extra_context_tokens,
            max_candidates=1,
        )
        return assessment.triage, eligible[0]

    async def create_and_persist_receipt(
        self,
        *,
        conversation_id: str,
        message_id: str,
        selected: SelectedRoute,
        activated_skills: list[str] | None = None,
        obsidian_refs: list[ObsidianRefItem] | None = None,
        attached_files: list[str] | None = None,
        escalated_from_receipt_id: str | None = None,
        translation_applied: bool = False,
        translation_engine: str | None = None,
        translation_provider: str | None = None,
        translation_direction: str | None = None,
        translation_tokens_saved: int = 0,
        translation_round_trip: bool = False,
        translation_skipped_reason: str | None = None,
        dlp_redacted_count: int = 0,
    ) -> RoutingReceipt:
        receipt_id = uuid4().hex
        skills_list = (
            list(activated_skills)
            if activated_skills is not None
            else list(selected.triage.skills)
        )
        obs_list = list(obsidian_refs or [])
        files_list = list(attached_files or [])
        obs_count = len(obs_list)
        est_usd, est_rub = self.estimate_receipt_cost(selected.model)

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO routing_receipts (
                    id, message_id, conversation_id, block_id, category_id, category_slug,
                    complexity, execution_mode, triage_source, triage_latency_ms,
                    provider_id, model_id, contour, cost_tier, proxy_policy_applied,
                    egress_country, activated_skills_json, obsidian_chunks_count,
                    estimated_cost_usd, estimated_cost_rub, decision_reason,
                    escalation_targets_json, escalated_from_receipt_id,
                    translation_applied, translation_engine, translation_provider,
                    translation_direction, translation_tokens_saved,
                    translation_round_trip, translation_skipped_reason,
                    dlp_redacted_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    receipt_id,
                    message_id,
                    conversation_id,
                    selected.triage.block_id.value,
                    selected.triage.category_id,
                    selected.triage.category_slug,
                    selected.triage.complexity,
                    selected.triage.execution_mode.value,
                    selected.triage_source.value,
                    selected.triage_latency_ms,
                    selected.provider.id,
                    selected.model.id,
                    selected.provider.contour.value,
                    selected.model.cost_tier.value,
                    selected.provider.proxy_policy.value,
                    selected.egress_country,
                    json.dumps(skills_list, ensure_ascii=False),
                    obs_count,
                    est_usd,
                    est_rub,
                    selected.decision_reason,
                    json.dumps(selected.escalation_targets, ensure_ascii=False),
                    escalated_from_receipt_id,
                    1 if translation_applied else 0,
                    translation_engine,
                    translation_provider,
                    translation_direction,
                    translation_tokens_saved,
                    1 if translation_round_trip else 0,
                    translation_skipped_reason,
                    max(0, dlp_redacted_count),
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        return RoutingReceipt(
            id=receipt_id,
            block_id=BlockId(selected.triage.block_id.value),
            category_id=selected.triage.category_id,
            category_slug=selected.triage.category_slug,
            complexity=selected.triage.complexity,
            execution_mode=selected.triage.execution_mode,
            triage_source=selected.triage_source,
            triage_latency_ms=selected.triage_latency_ms,
            fallback_used=selected.fallback_used,
            fallback_reason=selected.fallback_reason,
            provider_id=selected.provider.id,
            model_id=selected.model.id,
            contour=selected.provider.contour,
            cost_tier=selected.model.cost_tier,
            proxy_policy_applied=selected.provider.proxy_policy,
            egress_country=selected.egress_country,
            activated_skills=skills_list,
            obsidian_chunks_count=obs_count,
            obsidian_refs=obs_list,
            attached_files=files_list,
            estimated_cost_usd=est_usd,
            estimated_cost_rub=est_rub,
            decision_reason=selected.decision_reason,
            escalation_targets=selected.escalation_targets,
            translation_applied=translation_applied,
            translation_engine=translation_engine,
            translation_provider=translation_provider,
            translation_direction=translation_direction,
            translation_tokens_saved=translation_tokens_saved,
            translation_round_trip=translation_round_trip,
            translation_skipped_reason=translation_skipped_reason,
            dlp_redacted_count=max(0, dlp_redacted_count),
        )

    @staticmethod
    def resolve_translation_plan(
        *,
        prompt: str,
        selected: SelectedRoute,
        translator_enabled: bool,
        explicit_override: bool | None = None,
    ) -> tuple[bool, str | None]:
        """Decide under the hood whether RU<->EN translation applies based on model origin_country/native_language."""
        from app.services.translator import has_cyrillic, is_native_russian_model

        effective = translator_enabled if explicit_override is None else explicit_override
        if not effective or not has_cyrillic(prompt):
            return False, None
        if is_native_russian_model(selected.provider.id, selected.model, selected.provider):
            return False, "native_russian_model"
        return True, None

    async def update_receipt_after_fallback(
        self,
        *,
        receipt: RoutingReceipt,
        fallback_route: SelectedRoute,
        fallback_reason: str,
    ) -> RoutingReceipt:
        """Persist fallback route transition on an active RoutingReceipt before first token."""
        est_usd, est_rub = self.estimate_receipt_cost(fallback_route.model)
        updated_reason = f"[Fallback: {fallback_reason}] {fallback_route.decision_reason}"

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE routing_receipts
                SET provider_id = ?,
                    model_id = ?,
                    contour = ?,
                    cost_tier = ?,
                    proxy_policy_applied = ?,
                    egress_country = ?,
                    estimated_cost_usd = ?,
                    estimated_cost_rub = ?,
                    decision_reason = ?,
                    escalation_targets_json = ?
                WHERE id = ?;
                """,
                (
                    fallback_route.provider.id,
                    fallback_route.model.id,
                    fallback_route.provider.contour.value,
                    fallback_route.model.cost_tier.value,
                    fallback_route.provider.proxy_policy.value,
                    fallback_route.egress_country,
                    est_usd,
                    est_rub,
                    updated_reason,
                    json.dumps(fallback_route.escalation_targets, ensure_ascii=False),
                    receipt.id,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        return receipt.model_copy(
            update={
                "provider_id": fallback_route.provider.id,
                "model_id": fallback_route.model.id,
                "contour": fallback_route.provider.contour,
                "cost_tier": fallback_route.model.cost_tier,
                "proxy_policy_applied": fallback_route.provider.proxy_policy,
                "egress_country": fallback_route.egress_country,
                "estimated_cost_usd": est_usd,
                "estimated_cost_rub": est_rub,
                "decision_reason": updated_reason,
                "escalation_targets": fallback_route.escalation_targets,
                "fallback_used": True,
                "fallback_reason": fallback_reason,
            }
        )

    def estimate_receipt_cost(self, model: ProviderModel) -> tuple[float, float]:
        est_usd = 0.0
        est_rub = 0.0
        if model.billing_unit == "per_1m_tokens":
            est_cost = (500 / 1_000_000.0) * model.input_price + (
                500 / 1_000_000.0
            ) * model.output_price
            if model.currency == "USD":
                est_usd = round(est_cost, 6)
                est_rub = round(est_cost * self._quota.fx_usd_rub, 4)
            elif model.currency == "RUB":
                est_rub = round(est_cost, 4)
                est_usd = round(est_cost / self._quota.fx_usd_rub, 6) if self._quota.fx_usd_rub > 0 else 0.0
        return est_usd, est_rub
