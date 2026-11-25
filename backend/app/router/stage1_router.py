"""Stage 1 deterministic router: keyword triage, gate evaluation, fallback chain, and RoutingReceipt persistence."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from uuid import uuid4

from app.core.database import DatabaseManager
from app.core.models import (
    BlockId,
    CategoryRoutingRule,
    ChatPromptRequest,
    Contour,
    CostPreference,
    ExecutionMode,
    ObsidianRefItem,
    ProviderModel,
    ProviderStatus,
    ProxyPolicy,
    RoutingMatrixConfig,
    RoutingReceipt,
    TriageOutput,
    TriageSource,
    utc_now_iso,
)
from app.network.geo_drift import GeoDriftChecker
from app.providers.circuit_breaker import CircuitBreakerService
from app.providers.quota_ledger import QuotaLedgerService
from app.providers.registry import ProviderRegistryService


class RouteExhaustedError(RuntimeError):
    """Raised when all candidate routes fail eligibility gates."""

    def __init__(self, message: str, reasons: list[str]) -> None:
        super().__init__(message)
        self.message = message
        self.reasons = reasons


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


def heuristic_classify_prompt(
    prompt: str,
    matrix: RoutingMatrixConfig,
) -> tuple[TriageOutput, CategoryRoutingRule]:
    """Deterministic <5ms keyword classifier conforming to triage-output.schema.json."""
    low = prompt.lower()
    category_id = 1
    complexity = 2
    needs_web = False

    if any(kw in low for kw in ("sql", "pandas", "csv", "таблиц", "анализ данных", "bi ")):
        category_id = 4
    elif any(
        kw in low
        for kw in ("код", "python", "react", "typescript", "fastapi", "bug", "ошибк", "refactor", "тест", "def ", "class ")
    ):
        category_id = 5
        complexity = 2
    elif any(kw in low for kw in ("напиши статью", "редактура", "перевед", "copywriting", "текст")):
        category_id = 3
    elif any(kw in low for kw in ("найди в интернете", "исследование", "deep research", "источники")):
        category_id = 2
        needs_web = True
    elif any(kw in low for kw in ("формул", "матем", "докажи", "теорем", "физик")):
        category_id = 20
        complexity = 3

    if len(prompt) > 800:
        complexity = max(complexity, 3)

    rule = next((c for c in matrix.categories if c.category_id == category_id), matrix.categories[0])
    triage = TriageOutput(
        block_id=rule.block_id,
        category_id=rule.category_id,
        category_slug=rule.category_slug,
        complexity=complexity,
        needs_web_search=needs_web,
        skills=list(rule.default_skills[:5]),
        obsidian_queries=[],
        execution_mode=ExecutionMode.DIRECT_CHAT,
        recommended_pipeline_id=None,
        confidence=0.72,
        reasoning_brief=f"Deterministic keyword classification: category #{rule.category_id} ({rule.category_slug}).",
    )
    return triage, rule


class Stage1Router:
    """Evaluates explicit or matrix-based candidate routes through safety/quota/CB gates."""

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
    ) -> None:
        self._db = db
        self._registry = registry
        self._cb = circuit_breaker
        self._quota = quota_ledger
        self._geo = geo_checker
        self._matrix = matrix
        self._enable_mock = enable_mock

    def _build_candidate_refs(
        self,
        request: ChatPromptRequest,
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

        ordered: list[str] = []
        if request.cost_preference == CostPreference.LOCAL_ONLY:
            ordered.extend(t for t in rule.free_local_targets if t.startswith("ollama_local/"))
        elif request.cost_preference == CostPreference.ECO_FIRST:
            ordered.extend(rule.free_local_targets)
            ordered.extend(rule.fallback_chain)
            ordered.extend(rule.top_targets)
        elif request.cost_preference == CostPreference.QUALITY_FIRST:
            ordered.extend(rule.top_targets)
            ordered.extend(rule.fallback_chain)
            ordered.extend(rule.free_local_targets)
        else:
            ordered.extend(rule.top_targets)
            ordered.extend(rule.fallback_chain)
            ordered.extend(rule.free_local_targets)

        if self._enable_mock and request.cost_preference != CostPreference.LOCAL_ONLY:
            ordered.append("mock/mock-fast")

        # Preserve order without duplicates
        seen: set[str] = set()
        deduped: list[str] = []
        for item in ordered:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    async def preview_route(self, request: ChatPromptRequest) -> tuple[TriageOutput, SelectedRoute]:
        t0 = time.perf_counter()
        triage, rule = heuristic_classify_prompt(request.prompt, self._matrix)
        triage_source = (
            TriageSource.MANUAL_OVERRIDE
            if (request.explicit_provider_id or request.explicit_model_id)
            else TriageSource.HEURISTIC_FALLBACK
        )

        providers = await self._registry.list_providers()
        provider_map = {p.id: p for p in providers}
        candidate_refs = self._build_candidate_refs(request, rule)
        explicit_pinned = bool(request.explicit_provider_id or request.explicit_model_id)
        rejection_reasons: list[str] = []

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
                    model = next((m for m in provider.models if m.enabled), None)
                else:
                    model = next(
                        (m for m in provider.models if m.enabled and (m.model_slug == slug_part or m.id == ref)),
                        None,
                    )
                if model is None:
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

                # Gate 5: In auto mode, probe local_runtime availability quickly so offline Ollama falls back cleanly
                if not explicit_pinned and provider.contour == Contour.LOCAL_RUNTIME:
                    ping_res = await self._registry.ping_provider(provider.id)
                    if ping_res is None or not ping_res.ok:
                        detail = ping_res.detail if ping_res else "offline"
                        rejection_reasons.append(f"{provider.id}: local runtime unavailable ({detail})")
                        continue

                latency_ms = int((time.perf_counter() - t0) * 1000)
                if explicit_pinned:
                    reason = f"Explicit selection: {provider.display_name} ({model.model_slug}) via {provider.proxy_policy.value}"
                else:
                    reason = (
                        f"Category #{rule.category_id} ({rule.category_slug}) -> {model.id} "
                        f"({model.cost_tier.value}, {provider.proxy_policy.value})"
                    )
                    if rejection_reasons:
                        reason += f"; skipped: {'; '.join(rejection_reasons[:3])}"

                escalations = list(rule.escalation_targets[:3])
                if self._enable_mock and "mock/mock-reasoning" not in escalations and model.id != "mock/mock-reasoning":
                    escalations.append("mock/mock-reasoning")

                return triage, SelectedRoute(
                    provider=provider,
                    model=model,
                    triage=triage,
                    triage_source=triage_source,
                    triage_latency_ms=latency_ms,
                    egress_country=egress_country,
                    decision_reason=reason,
                    escalation_targets=escalations,
                )

        raise RouteExhaustedError(
            "No eligible provider/model passed routing gates.",
            reasons=rejection_reasons or ["No matching candidates"],
        )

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
        est_usd = 0.0
        est_rub = 0.0
        if selected.model.billing_unit == "per_1m_tokens":
            # Rough preview estimate for ~500 prompt + ~500 completion tokens
            est_cost = (500 / 1_000_000.0) * selected.model.input_price + (
                500 / 1_000_000.0
            ) * selected.model.output_price
            if selected.model.currency == "USD":
                est_usd = round(est_cost, 6)
                est_rub = round(est_cost * self._quota.fx_usd_rub, 4)
            elif selected.model.currency == "RUB":
                est_rub = round(est_cost, 4)
                est_usd = round(est_cost / self._quota.fx_usd_rub, 6)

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
                    escalation_targets_json, escalated_from_receipt_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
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
        )
