"""System health, audit log viewing/verification, and Stage 1 LLMOps analytics routes."""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app import __version__
from app.api.deps import ContainerDep
from app.core.models import (
    AuditChainVerifyResult,
    AuditLogEntry,
    AuditSeverity,
    HealthResponse,
)

router = APIRouter(prefix="/api/v1", tags=["System"])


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


@router.get("/analytics/llmops", tags=["LLMOps"])
async def get_llmops_analytics(container: ContainerDep) -> dict[str, Any]:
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
        by_provider = [dict(r) for r in await by_prov_cur.fetchall()]
        await by_prov_cur.close()
    finally:
        await conn.close()

    total_reqs = int(totals["total_requests"]) if totals else 0
    esc_count = int(totals["escalated_count"]) if totals else 0
    return {
        "total_requests": total_reqs,
        "total_prompt_tokens": int(totals["total_prompt_tokens"]) if totals else 0,
        "total_completion_tokens": int(totals["total_completion_tokens"]) if totals else 0,
        "total_cost_usd": round(float(totals["total_cost_usd"]), 6) if totals else 0.0,
        "total_cost_rub": round(float(totals["total_cost_rub"]), 4) if totals else 0.0,
        "avg_latency_ms": round(float(totals["avg_latency_ms"]), 1) if totals else 0.0,
        "escalation_rate_pct": round((esc_count / total_reqs) * 100.0, 2) if total_reqs > 0 else 0.0,
        "fx_usd_rub": container.quota_ledger.fx_usd_rub,
        "by_provider": by_provider,
    }
