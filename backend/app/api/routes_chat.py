"""Chat triage, completion streaming via WebSocket, generation stop, and 1-click escalation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import AppContainer, ContainerDep
from app.core.models import (
    AuditSeverity,
    ChatPromptRequest,
    Contour,
    CostPreference,
    ExecutionMode,
    RoutingReceipt,
    TriageSource,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import PathSecurityError
from app.memory.embeddings import estimate_tokens
from app.providers.base import ProviderCallError
from app.router.stage1_router import RouteExhaustedError, SelectedRoute

router = APIRouter(prefix="/api/v1/chat", tags=["Chat & Router"])


class TriagePreviewResponse(BaseModel):
    triage: dict[str, Any]
    triage_source: TriageSource
    triage_latency_ms: int
    required_contours: list[Contour]
    suggested_skills: list[str]
    escalation_recommended: bool
    receipt_preview: RoutingReceipt


class ChatCompletionAcceptedResponse(BaseModel):
    conversation_id: str
    message_id: str
    receipt: RoutingReceipt


class StopGenerationResponse(BaseModel):
    message_id: str
    cancelled: bool


class EscalateRequest(BaseModel):
    receipt_id: str
    target_model_id: str | None = None
    target_execution_mode: ExecutionMode | None = None


async def _load_history_messages(
    container: AppContainer,
    conversation_id: str,
    exclude_message_id: str,
) -> list[dict[str, str]]:
    conn = await container.db.open_connection()
    try:
        cur = await conn.execute(
            """
            SELECT id, role, content
            FROM messages
            WHERE conversation_id = ? AND id != ?
            ORDER BY created_at ASC, rowid ASC;
            """,
            (conversation_id, exclude_message_id),
        )
        rows = list(await cur.fetchall())
        await cur.close()
    finally:
        await conn.close()

    history = [
        {"role": str(r["role"]), "content": str(r["content"])}
        for r in rows
        if str(r["content"]).strip() != ""
    ]
    return history


async def _update_message_content(
    container: AppContainer,
    message_id: str,
    conversation_id: str,
    content: str,
) -> None:
    now = utc_now_iso()
    conn = await container.db.open_connection()
    try:
        await conn.execute(
            "UPDATE messages SET content = ? WHERE id = ?;",
            (content, message_id),
        )
        await conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?;",
            (now, conversation_id),
        )
        await conn.commit()
    finally:
        await conn.close()


def _receipt_ws_payload(
    *,
    receipt: RoutingReceipt,
    conversation_id: str,
    message_id: str,
) -> dict[str, Any]:
    return {
        "receipt_id": receipt.id,
        "conversation_id": conversation_id,
        "message_id": message_id,
        "block_id": receipt.block_id.value,
        "category_id": receipt.category_id,
        "category_slug": receipt.category_slug,
        "complexity": receipt.complexity,
        "execution_mode": receipt.execution_mode.value,
        "triage_source": receipt.triage_source.value,
        "triage_latency_ms": receipt.triage_latency_ms,
        "fallback_used": receipt.fallback_used,
        "fallback_reason": receipt.fallback_reason,
        "provider_id": receipt.provider_id,
        "model_id": receipt.model_id,
        "contour": receipt.contour.value,
        "cost_tier": receipt.cost_tier.value,
        "proxy_policy_applied": receipt.proxy_policy_applied.value,
        "egress_country": receipt.egress_country,
        "activated_skills": receipt.activated_skills,
        "obsidian_chunks_count": receipt.obsidian_chunks_count,
        "obsidian_refs": [ref.model_dump() for ref in receipt.obsidian_refs],
        "attached_files": receipt.attached_files,
        "estimated_cost_usd": receipt.estimated_cost_usd,
        "estimated_cost_rub": receipt.estimated_cost_rub,
        "decision_reason": receipt.decision_reason,
        "escalation_targets": receipt.escalation_targets,
    }


async def _pick_next_fallback_route(
    container: AppContainer,
    remaining_candidates: list[SelectedRoute],
    failed_providers: set[str] | None = None,
) -> tuple[int, SelectedRoute] | None:
    blocked_providers = failed_providers or set()
    for offset, cand in enumerate(remaining_candidates):
        if cand.provider.id in blocked_providers:
            continue
        cb_ok, _, _ = await container.circuit_breaker.can_execute(cand.provider.id)
        if not cb_ok:
            continue
        quota_ok, _ = await container.quota_ledger.has_available_quota(cand.provider.id)
        if not quota_ok:
            continue
        return offset, cand
    return None


async def _stream_chat_task(
    *,
    container: AppContainer,
    conversation_id: str,
    assistant_message_id: str,
    candidate_routes: list[SelectedRoute],
    receipt: RoutingReceipt,
    escalated: bool,
    system_prompt: str = "",
) -> None:
    t0 = time.perf_counter()
    accumulated: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    reasoning_tokens = 0

    active_idx = 0
    active_route = candidate_routes[0]
    active_receipt = receipt
    failed_providers: set[str] = set()

    try:
        # Yield briefly so the HTTP 202 response can reach the client before deltas fly.
        await asyncio.sleep(0)
        history = await _load_history_messages(container, conversation_id, assistant_message_id)
        if system_prompt.strip():
            history = [{"role": "system", "content": system_prompt}, *history]

        while True:
            current_route = candidate_routes[active_idx]
            active_route = current_route
            try:
                cb_ok, _cb_state, cb_reason = await container.circuit_breaker.can_execute(
                    current_route.provider.id
                )
                if not cb_ok:
                    raise ProviderCallError(
                        cb_reason or f"Circuit breaker OPEN for {current_route.provider.id}",
                        error_code="CIRCUIT_OPEN",
                    )
                quota_ok, quota_reason = await container.quota_ledger.has_available_quota(
                    current_route.provider.id
                )
                if not quota_ok:
                    raise ProviderCallError(
                        quota_reason or f"Quota exhausted for {current_route.provider.id}",
                        error_code="QUOTA_EXHAUSTED",
                    )

                adapter = container.registry.resolve_adapter(current_route.provider)
                if adapter is None:
                    raise ProviderCallError(
                        f"No adapter available for contour {current_route.provider.contour.value}",
                        error_code="ADAPTER_UNAVAILABLE",
                    )

                async for chunk in adapter.stream_chat(
                    provider=current_route.provider,
                    model_slug=current_route.model.model_slug,
                    messages=history,
                ):
                    if chunk.delta_text:
                        accumulated.append(chunk.delta_text)
                        await container.ws_hub.broadcast(
                            WsDirection.SERVER_TO_CLIENT,
                            WsEventType.CHAT_DELTA,
                            {
                                "conversation_id": conversation_id,
                                "message_id": assistant_message_id,
                                "delta_text": chunk.delta_text,
                                "is_reasoning": chunk.is_reasoning,
                            },
                        )
                    if chunk.prompt_tokens is not None:
                        prompt_tokens = chunk.prompt_tokens
                    if chunk.completion_tokens is not None:
                        completion_tokens = chunk.completion_tokens
                    if chunk.reasoning_tokens is not None:
                        reasoning_tokens = chunk.reasoning_tokens
                break
            except ProviderCallError as exc:
                safe_msg = container.redactor.redact(exc.message)
                failed_providers.add(current_route.provider.id)
                if exc.error_code not in {"CIRCUIT_OPEN", "QUOTA_EXHAUSTED"}:
                    await container.circuit_breaker.record_failure(
                        current_route.provider.id,
                        status_code=exc.status_code,
                        error_code=exc.error_code,
                        message=safe_msg,
                        retry_after_sec=exc.retry_after_sec,
                        geo_blocked=exc.is_geo_blocked,
                    )

                # Runtime automatic fallback only before first token arrives to client
                next_pick = (
                    await _pick_next_fallback_route(
                        container,
                        candidate_routes[active_idx + 1 :],
                        failed_providers=failed_providers,
                    )
                    if not accumulated
                    else None
                )
                if next_pick is not None:
                    offset, fallback_route = next_pick
                    fallback_reason = f"{current_route.model.id}: {safe_msg}"
                    await container.audit.log_event(
                        event_type="ROUTE_FALLBACK",
                        actor="router",
                        severity=AuditSeverity.WARN,
                        target_type="routing_receipt",
                        target_id=active_receipt.id,
                        payload={
                            "from_provider": current_route.provider.id,
                            "from_model": current_route.model.id,
                            "to_provider": fallback_route.provider.id,
                            "to_model": fallback_route.model.id,
                            "error_code": exc.error_code,
                            "reason": safe_msg,
                        },
                    )
                    active_receipt = await container.router.update_receipt_after_fallback(
                        receipt=active_receipt,
                        fallback_route=fallback_route,
                        fallback_reason=fallback_reason,
                    )
                    await container.ws_hub.broadcast(
                        WsDirection.SERVER_TO_CLIENT,
                        WsEventType.CHAT_RECEIPT,
                        _receipt_ws_payload(
                            receipt=active_receipt,
                            conversation_id=conversation_id,
                            message_id=assistant_message_id,
                        ),
                    )
                    active_idx = active_idx + 1 + offset
                    continue

                latency_ms = int((time.perf_counter() - t0) * 1000)
                partial_text = "".join(accumulated)
                stored_text = (
                    partial_text
                    if partial_text
                    else f"[Ошибка {current_route.provider.id}: {safe_msg}]"
                )
                await _update_message_content(
                    container,
                    assistant_message_id,
                    conversation_id,
                    stored_text,
                )
                await container.ws_hub.broadcast(
                    WsDirection.SERVER_TO_CLIENT,
                    WsEventType.SYSTEM_ERROR,
                    {
                        "error_code": exc.error_code,
                        "message": safe_msg,
                        "recoverable": True,
                    },
                )
                await container.ws_hub.broadcast(
                    WsDirection.SERVER_TO_CLIENT,
                    WsEventType.CHAT_COMPLETED,
                    {
                        "conversation_id": conversation_id,
                        "message_id": assistant_message_id,
                        "finish_reason": "fallback_required",
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": max(0, len(partial_text) // 4),
                        "cost_usd": 0.0,
                        "cost_rub": 0.0,
                        "latency_ms": latency_ms,
                    },
                )
                return

        full_text = "".join(accumulated)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        await _update_message_content(container, assistant_message_id, conversation_id, full_text)
        await container.circuit_breaker.record_success(active_route.provider.id)
        usage = await container.quota_ledger.record_usage(
            provider_id=active_route.provider.id,
            model=active_route.model,
            receipt_id=active_receipt.id,
            category_id=active_receipt.category_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=latency_ms,
            escalated=escalated,
            conversation_id=conversation_id,
        )

        await container.ws_hub.broadcast(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.CHAT_COMPLETED,
            {
                "conversation_id": conversation_id,
                "message_id": assistant_message_id,
                "finish_reason": "stop",
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "cost_usd": usage.cost_usd,
                "cost_rub": usage.cost_rub,
                "latency_ms": latency_ms,
            },
        )
    except asyncio.CancelledError:
        partial_text = "".join(accumulated)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        await _update_message_content(
            container,
            assistant_message_id,
            conversation_id,
            partial_text or "[Генерация остановлена пользователем]",
        )
        await container.ws_hub.broadcast(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.CHAT_COMPLETED,
            {
                "conversation_id": conversation_id,
                "message_id": assistant_message_id,
                "finish_reason": "cancelled",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": max(0, len(partial_text) // 4),
                "cost_usd": 0.0,
                "cost_rub": 0.0,
                "latency_ms": latency_ms,
            },
        )
        raise
    except Exception as exc:  # unexpected runtime error
        safe_msg = container.redactor.redact(f"{type(exc).__name__}: {exc}")
        latency_ms = int((time.perf_counter() - t0) * 1000)
        await _update_message_content(
            container,
            assistant_message_id,
            conversation_id,
            "".join(accumulated) or f"[Внутренняя ошибка: {safe_msg}]",
        )
        await container.ws_hub.broadcast(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.SYSTEM_ERROR,
            {
                "error_code": "INTERNAL_STREAM_ERROR",
                "message": safe_msg,
                "recoverable": True,
            },
        )
        await container.ws_hub.broadcast(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.CHAT_COMPLETED,
            {
                "conversation_id": conversation_id,
                "message_id": assistant_message_id,
                "finish_reason": "fallback_required",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cost_usd": 0.0,
                "cost_rub": 0.0,
                "latency_ms": latency_ms,
            },
        )
    finally:
        container.ws_hub.unregister_stream(assistant_message_id)


async def _start_completion(
    *,
    container: AppContainer,
    req: ChatPromptRequest,
    escalated_from_receipt_id: str | None = None,
) -> ChatCompletionAcceptedResponse:
    conv_id = req.conversation_id
    conv_project_id: str | None = req.project_id
    if conv_id:
        conn_check = await container.db.open_connection()
        try:
            cur = await conn_check.execute(
                "SELECT id, project_id FROM conversations WHERE id = ?;",
                (conv_id,),
            )
            existing = await cur.fetchone()
            await cur.close()
        finally:
            await conn_check.close()
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Conversation {conv_id!r} not found")
        if conv_project_id is None and existing["project_id"]:
            conv_project_id = str(existing["project_id"])

    try:
        assessment, candidate_routes, _reasons = await container.router.select_candidate_routes(req)
    except RouteExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ROUTE_EXHAUSTED",
                "message": exc.message,
                "details": {"reasons": exc.reasons},
            },
        ) from exc

    try:
        assembled = await container.context_builder.build(
            request=req,
            triage=assessment.triage,
            conversation_project_id=conv_project_id,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "CONTEXT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "CONTEXT_ERROR", "message": str(exc)},
        ) from exc

    # Re-evaluate candidate routes when assembled context exceeds primary model's context window
    total_tokens_est = estimate_tokens(req.prompt) + assembled.total_tokens_est
    if candidate_routes[0].model.context_window < total_tokens_est + 256:
        try:
            assessment, candidate_routes, _reasons = await container.router.select_candidate_routes(
                req,
                extra_context_tokens=assembled.total_tokens_est,
            )
        except RouteExhaustedError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error_code": "ROUTE_EXHAUSTED",
                    "message": exc.message,
                    "details": {"reasons": exc.reasons},
                },
            ) from exc

    selected = candidate_routes[0]

    now = utc_now_iso()
    user_msg_id = uuid4().hex
    assistant_msg_id = uuid4().hex
    obsidian_refs_payload = [ref.model_dump() for ref in assembled.obsidian_refs]

    conn = await container.db.open_connection()
    try:
        if not conv_id:
            conv_id = uuid4().hex
            auto_title = req.prompt.strip().splitlines()[0][:64] or "Новый диалог"
            await conn.execute(
                """
                INSERT INTO conversations (id, project_id, title, cost_preference, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    conv_id,
                    assembled.project_id or req.project_id,
                    auto_title,
                    req.cost_preference.value,
                    now,
                    now,
                ),
            )

        await conn.execute(
            """
            INSERT INTO messages (
                id, conversation_id, role, content, attachments_json,
                obsidian_refs_json, skills_used_json, created_at
            ) VALUES (?, ?, 'user', ?, ?, ?, ?, ?);
            """,
            (
                user_msg_id,
                conv_id,
                req.prompt,
                json.dumps(assembled.attached_files, ensure_ascii=False),
                json.dumps(obsidian_refs_payload, ensure_ascii=False),
                json.dumps(assembled.activated_skills, ensure_ascii=False),
                now,
            ),
        )
        await conn.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, created_at)
            VALUES (?, ?, 'assistant', '', ?);
            """,
            (assistant_msg_id, conv_id, utc_now_iso()),
        )
        await conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?;",
            (now, conv_id),
        )
        await conn.commit()
    finally:
        await conn.close()

    assert conv_id is not None
    receipt = await container.router.create_and_persist_receipt(
        conversation_id=conv_id,
        message_id=assistant_msg_id,
        selected=selected,
        activated_skills=assembled.activated_skills,
        obsidian_refs=assembled.obsidian_refs,
        attached_files=assembled.attached_files,
        escalated_from_receipt_id=escalated_from_receipt_id,
    )

    await container.ws_hub.broadcast(
        WsDirection.SERVER_TO_CLIENT,
        WsEventType.CHAT_RECEIPT,
        _receipt_ws_payload(
            receipt=receipt,
            conversation_id=conv_id,
            message_id=assistant_msg_id,
        ),
    )

    task = asyncio.create_task(
        _stream_chat_task(
            container=container,
            conversation_id=conv_id,
            assistant_message_id=assistant_msg_id,
            candidate_routes=candidate_routes,
            receipt=receipt,
            escalated=escalated_from_receipt_id is not None,
            system_prompt=assembled.system_prompt,
        )
    )
    container.ws_hub.register_stream(assistant_msg_id, task)

    return ChatCompletionAcceptedResponse(
        conversation_id=conv_id,
        message_id=assistant_msg_id,
        receipt=receipt,
    )


@router.post("/triage", response_model=TriagePreviewResponse)
async def preview_triage(
    req: ChatPromptRequest,
    container: ContainerDep,
) -> TriagePreviewResponse:
    try:
        assessment, candidate_routes, _reasons = await container.router.select_candidate_routes(
            req,
            max_candidates=2,
        )
    except RouteExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ROUTE_EXHAUSTED",
                "message": exc.message,
                "details": {"reasons": exc.reasons},
            },
        ) from exc

    try:
        assembled = await container.context_builder.build(
            request=req,
            triage=assessment.triage,
            conversation_project_id=req.project_id,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "CONTEXT_NOT_FOUND", "message": str(exc)},
        ) from exc

    total_tokens_est = estimate_tokens(req.prompt) + assembled.total_tokens_est
    if candidate_routes[0].model.context_window < total_tokens_est + 256:
        try:
            assessment, candidate_routes, _reasons = await container.router.select_candidate_routes(
                req,
                extra_context_tokens=assembled.total_tokens_est,
                max_candidates=2,
            )
        except RouteExhaustedError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error_code": "ROUTE_EXHAUSTED",
                    "message": exc.message,
                    "details": {"reasons": exc.reasons},
                },
            ) from exc

    selected = candidate_routes[0]
    triage = assessment.triage
    est_usd, est_rub = container.router.estimate_receipt_cost(selected.model)
    suggested_skills = assembled.activated_skills or list(triage.skills)
    contours: list[Contour] = []
    for raw_c in selected.required_contours:
        with contextlib.suppress(ValueError):
            contours.append(Contour(raw_c))
    if not contours:
        contours = [selected.provider.contour]

    receipt = RoutingReceipt(
        id="preview",
        block_id=triage.block_id,
        category_id=triage.category_id,
        category_slug=triage.category_slug,
        complexity=triage.complexity,
        execution_mode=triage.execution_mode,
        triage_source=selected.triage_source,
        triage_latency_ms=selected.triage_latency_ms,
        fallback_used=False,
        fallback_reason=None,
        provider_id=selected.provider.id,
        model_id=selected.model.id,
        contour=selected.provider.contour,
        cost_tier=selected.model.cost_tier,
        proxy_policy_applied=selected.provider.proxy_policy,
        egress_country=selected.egress_country,
        activated_skills=suggested_skills,
        obsidian_chunks_count=assembled.obsidian_chunks_count,
        obsidian_refs=assembled.obsidian_refs,
        attached_files=assembled.attached_files,
        estimated_cost_usd=est_usd,
        estimated_cost_rub=est_rub,
        decision_reason=selected.decision_reason,
        escalation_targets=selected.escalation_targets,
    )
    return TriagePreviewResponse(
        triage=triage.model_dump(mode="json"),
        triage_source=selected.triage_source,
        triage_latency_ms=selected.triage_latency_ms,
        required_contours=contours,
        suggested_skills=suggested_skills,
        escalation_recommended=selected.escalation_recommended,
        receipt_preview=receipt,
    )


@router.post(
    "/completions",
    response_model=ChatCompletionAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_chat_completion(
    req: ChatPromptRequest,
    container: ContainerDep,
) -> ChatCompletionAcceptedResponse:
    return await _start_completion(container=container, req=req)


@router.post("/completions/{message_id}/stop", response_model=StopGenerationResponse)
async def stop_chat_completion(
    message_id: str,
    container: ContainerDep,
) -> StopGenerationResponse:
    cancelled = container.ws_hub.cancel_stream(message_id)
    return StopGenerationResponse(message_id=message_id, cancelled=cancelled)


@router.post(
    "/escalate",
    response_model=ChatCompletionAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def escalate_chat_completion(
    body: EscalateRequest,
    container: ContainerDep,
) -> ChatCompletionAcceptedResponse:
    conn = await container.db.open_connection()
    try:
        r_cur = await conn.execute(
            "SELECT * FROM routing_receipts WHERE id = ?;",
            (body.receipt_id,),
        )
        rec = await r_cur.fetchone()
        await r_cur.close()
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Receipt {body.receipt_id!r} not found")

        conv_id = str(rec["conversation_id"])
        c_cur = await conn.execute(
            "SELECT project_id FROM conversations WHERE id = ?;",
            (conv_id,),
        )
        conv_row = await c_cur.fetchone()
        await c_cur.close()

        m_cur = await conn.execute(
            """
            SELECT content, attachments_json, obsidian_refs_json, skills_used_json
            FROM messages
            WHERE conversation_id = ? AND role = 'user'
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1;
            """,
            (conv_id,),
        )
        msg_row = await m_cur.fetchone()
        await m_cur.close()
    finally:
        await conn.close()

    if msg_row is None:
        raise HTTPException(status_code=404, detail="No user message found for escalation")

    target_model = body.target_model_id
    if not target_model:
        targets = json.loads(str(rec["escalation_targets_json"] or "[]"))
        if targets:
            target_model = str(targets[0])

    prev_files = [str(x) for x in json.loads(str(msg_row["attachments_json"] or "[]"))]
    prev_obs_raw = json.loads(str(msg_row["obsidian_refs_json"] or "[]"))
    prev_obs: list[str] = []
    for item in prev_obs_raw:
        rel = item.get("rel_path") if isinstance(item, dict) else str(item)
        if rel and rel not in prev_obs:
            prev_obs.append(str(rel))
    prev_skills = [str(x) for x in json.loads(str(msg_row["skills_used_json"] or "[]"))]

    req = ChatPromptRequest(
        conversation_id=conv_id,
        project_id=str(conv_row["project_id"]) if conv_row and conv_row["project_id"] else None,
        prompt=str(msg_row["content"]),
        cost_preference=CostPreference.QUALITY_FIRST,
        explicit_model_id=target_model,
        mentioned_files=prev_files,
        mentioned_obsidian_notes=prev_obs,
        mentioned_skills=prev_skills,
    )
    return await _start_completion(
        container=container,
        req=req,
        escalated_from_receipt_id=str(rec["id"]),
    )
