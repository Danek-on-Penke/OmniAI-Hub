"""System health, audit log viewing/verification, and Stage 3 LLMOps analytics routes."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app import __version__
from app.api.deps import ContainerDep
from app.core.models import (
    AuditChainVerifyResult,
    AuditLogEntry,
    AuditSeverity,
    BlockId,
    HealthResponse,
    LlmOpsAnalytics,
    LlmOpsCategoryBreakdown,
    LlmOpsDayBreakdown,
    LlmOpsProviderBreakdown,
    QuotasAnalyticsResponse,
    SystemPreferencesResponse,
    SystemPreferencesUpdateRequest,
    TokensSummaryResponse,
)
from app.services.translator import (
    TranslatorStatusResponse,
    TranslatorUnavailableError,
    TranslatorUpdateRequest,
)

router = APIRouter(prefix="/api/v1", tags=["System"])

_DEFAULT_FLAGSHIP_IN_PER_1M = 2.50
_DEFAULT_FLAGSHIP_OUT_PER_1M = 10.00


@router.get("/health", response_model=HealthResponse)
async def get_health(container: ContainerDep) -> HealthResponse:
    uptime = max(0.0, round(time.monotonic() - container.started_monotonic, 3))
    return HealthResponse(
        status="ok",
        version=__version__,
        mode=container.settings.mode,
        uptime_sec=uptime,
    )


@router.get("/audit", response_model=list[AuditLogEntry], tags=["Approvals & Audit"])
async def list_audit_logs(
    container: ContainerDep,
    severity: Annotated[AuditSeverity | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AuditLogEntry]:
    return await container.audit.list_entries(severity=severity, limit=limit)


@router.get("/audit/verify-chain", response_model=AuditChainVerifyResult, tags=["Approvals & Audit"])
async def verify_audit_chain(container: ContainerDep) -> AuditChainVerifyResult:
    valid, total, broken_seq, reason = await container.audit.verify_chain()
    return AuditChainVerifyResult(
        valid=valid,
        total_entries=total,
        broken_seq_no=broken_seq,
        reason=reason,
    )


@router.get("/analytics/llmops", response_model=LlmOpsAnalytics, tags=["LLMOps"])
async def get_llmops_analytics(container: ContainerDep) -> LlmOpsAnalytics:
    category_meta = {
        c.category_id: (c.category_slug, c.block_id)
        for c in container.routing_matrix_cfg.categories
    }
    fx_usd_rub = container.quota_ledger.fx_usd_rub

    conn = await container.db.open_connection()
    try:
        cur = await conn.execute(
            """
            SELECT
                COUNT(*) AS total_requests,
                COALESCE(SUM(prompt_tokens), 0) AS total_prompt_tokens,
                COALESCE(SUM(completion_tokens), 0) AS total_completion_tokens,
                COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
                COALESCE(SUM(cost_rub), 0.0) AS total_cost_rub,
                COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms,
                COALESCE(SUM(escalated), 0) AS escalated_count
            FROM usage_ledger;
            """
        )
        totals = await cur.fetchone()
        await cur.close()

        by_prov_cur = await conn.execute(
            """
            SELECT
                provider_id,
                COUNT(*) AS requests,
                COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens,
                COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
                COALESCE(SUM(cost_rub), 0.0) AS cost_rub
            FROM usage_ledger
            GROUP BY provider_id
            ORDER BY cost_usd DESC, requests DESC;
            """
        )
        by_provider = [
            LlmOpsProviderBreakdown(
                provider_id=str(r["provider_id"]),
                requests=int(r["requests"]),
                tokens=int(r["tokens"]),
                cost_usd=round(float(r["cost_usd"]), 6),
                cost_rub=round(float(r["cost_rub"]), 4),
            )
            for r in await by_prov_cur.fetchall()
        ]
        await by_prov_cur.close()

        by_cat_cur = await conn.execute(
            """
            SELECT
                category_id,
                COUNT(*) AS requests,
                COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens,
                COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
                COALESCE(SUM(cost_rub), 0.0) AS cost_rub,
                COALESCE(SUM(escalated), 0) AS escalated_count
            FROM usage_ledger
            GROUP BY category_id
            ORDER BY requests DESC, category_id ASC;
            """
        )
        by_category: list[LlmOpsCategoryBreakdown] = []
        for r in await by_cat_cur.fetchall():
            cid = int(r["category_id"])
            slug, block_id = category_meta.get(cid, (f"category_{cid}", BlockId.I))
            by_category.append(
                LlmOpsCategoryBreakdown(
                    category_id=cid,
                    category_slug=slug,
                    block_id=block_id,
                    requests=int(r["requests"]),
                    tokens=int(r["tokens"]),
                    cost_usd=round(float(r["cost_usd"]), 6),
                    cost_rub=round(float(r["cost_rub"]), 4),
                    escalated_count=int(r["escalated_count"]),
                )
            )
        await by_cat_cur.close()

        by_day_cur = await conn.execute(
            """
            SELECT
                substr(created_at, 1, 10) AS date,
                COUNT(*) AS requests,
                COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens,
                COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
                COALESCE(SUM(cost_rub), 0.0) AS cost_rub
            FROM usage_ledger
            GROUP BY substr(created_at, 1, 10)
            ORDER BY date ASC;
            """
        )
        by_day = [
            LlmOpsDayBreakdown(
                date=str(r["date"]),
                requests=int(r["requests"]),
                tokens=int(r["tokens"]),
                cost_usd=round(float(r["cost_usd"]), 6),
                cost_rub=round(float(r["cost_rub"]), 4),
            )
            for r in await by_day_cur.fetchall()
        ]
        await by_day_cur.close()

        fb_rec_cur = await conn.execute(
            """
            SELECT
                COUNT(*) AS total_receipts,
                COALESCE(SUM(CASE WHEN decision_reason LIKE '[Fallback:%' THEN 1 ELSE 0 END), 0) AS fb_receipts
            FROM routing_receipts;
            """
        )
        fb_rec_row = await fb_rec_cur.fetchone()
        await fb_rec_cur.close()

        audit_cur = await conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN event_type = 'ROUTE_FALLBACK' THEN 1 ELSE 0 END), 0) AS fb_audit,
                COALESCE(SUM(CASE WHEN event_type IN ('CIRCUIT_OPENED', 'GEO_DRIFT_DETECTED') THEN 1 ELSE 0 END), 0) AS cb_trips
            FROM audit_logs;
            """
        )
        audit_row = await audit_cur.fetchone()
        await audit_cur.close()

        # Baseline flagship pricing for savings estimate (USD per 1M tokens)
        flag_cur = await conn.execute(
            """
            SELECT AVG(input_price) AS avg_in, AVG(output_price) AS avg_out
            FROM models
            WHERE cost_tier = 'flagship_api'
              AND currency = 'USD'
              AND billing_unit = 'per_1m_tokens'
              AND enabled = 1
              AND input_price > 0;
            """
        )
        flag_row = await flag_cur.fetchone()
        await flag_cur.close()

        flag_in = (
            float(flag_row["avg_in"])
            if flag_row and flag_row["avg_in"] is not None
            else _DEFAULT_FLAGSHIP_IN_PER_1M
        )
        flag_out = (
            float(flag_row["avg_out"])
            if flag_row and flag_row["avg_out"] is not None
            else _DEFAULT_FLAGSHIP_OUT_PER_1M
        )

        savings_cur = await conn.execute(
            """
            SELECT
                u.prompt_tokens,
                u.completion_tokens,
                u.cost_usd,
                COALESCE(m.cost_tier, 'cheap_api') AS cost_tier
            FROM usage_ledger u
            LEFT JOIN models m ON m.id = u.model_id;
            """
        )
        savings_rows = list(await savings_cur.fetchall())
        await savings_cur.close()
    finally:
        await conn.close()

    total_reqs = int(totals["total_requests"]) if totals else 0
    esc_count = int(totals["escalated_count"]) if totals else 0
    total_receipts = int(fb_rec_row["total_receipts"]) if fb_rec_row else 0
    fb_receipts = int(fb_rec_row["fb_receipts"]) if fb_rec_row else 0
    fb_audit = int(audit_row["fb_audit"]) if audit_row else 0
    circuit_trips = int(audit_row["cb_trips"]) if audit_row else 0

    fallback_count = max(fb_receipts, fb_audit)
    denom = max(total_reqs, total_receipts)
    fallback_rate_pct = round((fallback_count / denom) * 100.0, 2) if denom > 0 else 0.0

    saved_usd = 0.0
    for sr in savings_rows:
        tier = str(sr["cost_tier"])
        if tier == "flagship_api":
            continue
        p_tok = int(sr["prompt_tokens"] or 0)
        c_tok = int(sr["completion_tokens"] or 0)
        actual_usd = float(sr["cost_usd"] or 0.0)
        baseline_usd = (p_tok / 1_000_000.0) * flag_in + (c_tok / 1_000_000.0) * flag_out
        if baseline_usd > actual_usd:
            saved_usd += baseline_usd - actual_usd

    estimated_savings_usd = round(saved_usd, 6)
    estimated_savings_rub = round(saved_usd * fx_usd_rub, 4)

    return LlmOpsAnalytics(
        total_requests=total_reqs,
        total_prompt_tokens=int(totals["total_prompt_tokens"]) if totals else 0,
        total_completion_tokens=int(totals["total_completion_tokens"]) if totals else 0,
        total_cost_usd=round(float(totals["total_cost_usd"]), 6) if totals else 0.0,
        total_cost_rub=round(float(totals["total_cost_rub"]), 4) if totals else 0.0,
        avg_latency_ms=round(float(totals["avg_latency_ms"]), 1) if totals else 0.0,
        escalation_rate_pct=round((esc_count / total_reqs) * 100.0, 2) if total_reqs > 0 else 0.0,
        fallback_count=fallback_count,
        fallback_rate_pct=fallback_rate_pct,
        circuit_trip_count=circuit_trips,
        estimated_savings_usd=estimated_savings_usd,
        estimated_savings_rub=estimated_savings_rub,
        fx_usd_rub=fx_usd_rub,
        by_provider=by_provider,
        by_category=by_category,
        by_day=by_day,
    )


@router.get("/analytics/tokens/summary", response_model=TokensSummaryResponse, tags=["LLMOps"])
async def get_tokens_summary(container: ContainerDep) -> TokensSummaryResponse:
    return await container.quota_ledger.get_tokens_summary()


@router.get("/analytics/quotas", response_model=QuotasAnalyticsResponse, tags=["LLMOps"])
async def get_quotas_analytics(container: ContainerDep) -> QuotasAnalyticsResponse:
    return await container.quota_ledger.get_quotas_analytics()


@router.get("/system/translator", response_model=TranslatorStatusResponse, tags=["System"])
async def get_translator_settings(container: ContainerDep) -> TranslatorStatusResponse:
    return container.translator_service.get_status(refresh_probe=True)


@router.put("/system/translator", response_model=TranslatorStatusResponse, tags=["System"])
async def update_translator_settings(
    body: TranslatorUpdateRequest,
    container: ContainerDep,
) -> TranslatorStatusResponse:
    try:
        return container.translator_service.update_config(body)
    except TranslatorUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "TRANSLATOR_ENGINE_UNAVAILABLE", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error_code": "TRANSLATOR_UPDATE_FAILED", "message": str(exc)},
        ) from exc


@router.get("/system/preferences", response_model=SystemPreferencesResponse, tags=["System"])
async def get_system_preferences(container: ContainerDep) -> SystemPreferencesResponse:
    return SystemPreferencesResponse(
        auto_megaprompt_short_complex=container.settings.auto_megaprompt_short_complex,
        dlp_enabled=container.settings.dlp_enabled,
        dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
    )


@router.put("/system/preferences", response_model=SystemPreferencesResponse, tags=["System"])
async def update_system_preferences(
    body: SystemPreferencesUpdateRequest,
    container: ContainerDep,
) -> SystemPreferencesResponse:
    next_auto_mega = (
        body.auto_megaprompt_short_complex
        if body.auto_megaprompt_short_complex is not None
        else container.settings.auto_megaprompt_short_complex
    )
    next_dlp = body.dlp_enabled if body.dlp_enabled is not None else container.settings.dlp_enabled
    next_paid = (
        body.dlp_allow_paid_zero_retention
        if body.dlp_allow_paid_zero_retention is not None
        else container.settings.dlp_allow_paid_zero_retention
    )
    container.settings.persist_preferences_config(
        auto_megaprompt_short_complex=next_auto_mega,
        dlp_enabled=next_dlp,
        dlp_allow_paid_zero_retention=next_paid,
    )
    return SystemPreferencesResponse(
        auto_megaprompt_short_complex=container.settings.auto_megaprompt_short_complex,
        dlp_enabled=container.settings.dlp_enabled,
        dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
    )
