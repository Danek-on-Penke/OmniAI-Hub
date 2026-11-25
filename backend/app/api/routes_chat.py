"""Chat triage, completion streaming via WebSocket, generation stop, and 1-click escalation."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import AppContainer, ContainerDep
from app.core.models import (
    ChatPromptRequest,
    CostPreference,
    ExecutionMode,
    RoutingReceipt,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.providers.base import ProviderCallError
from app.router.stage1_router import RouteExhaustedError, SelectedRoute

router = APIRouter(prefix="/api/v1/chat", tags=["Chat & Router"])


class TriagePreviewResponse(BaseModel):
    triage: dict[str, Any]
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


async def _stream_chat_task(
    *,
    container: AppContainer,
    conversation_id: str,
    assistant_message_id: str,
    selected: SelectedRoute,
    receipt: RoutingReceipt,
    escalated: bool,
) -> None:
    t0 = time.perf_counter()
    accumulated: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    reasoning_tokens = 0

    try:
        # Yield briefly so the HTTP 202 response can reach the client before deltas fly.
        await asyncio.sleep(0)
        history = await _load_history_messages(container, conversation_id, assistant_message_id)
        adapter = container.registry.resolve_adapter(selected.provider)
        if adapter is None:
            raise ProviderCallError(
                f"No adapter available for contour {selected.provider.contour.value}",
                error_code="ADAPTER_UNAVAILABLE",
            )

        async for chunk in adapter.stream_chat(
            provider=selected.provider,
            model_slug=selected.model.model_slug,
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

        full_text = "".join(accumulated)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        await _update_message_content(container, assistant_message_id, conversation_id, full_text)
        await container.circuit_breaker.record_success(selected.provider.id)
        usage = await container.quota_ledger.record_usage(
            provider_id=selected.provider.id,
            model=selected.model,
            receipt_id=receipt.id,
            category_id=receipt.category_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=latency_ms,
            escalated=escalated,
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
    except ProviderCallError as exc:
        safe_msg = container.redactor.redact(exc.message)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        await container.circuit_breaker.record_failure(
            selected.provider.id,
            status_code=exc.status_code,
            error_code=exc.error_code,
            message=safe_msg,
            retry_after_sec=exc.retry_after_sec,
            geo_blocked=exc.is_geo_blocked,
        )
        partial_text = "".join(accumulated)
        stored_text = partial_text if partial_text else f"[Ошибка {selected.provider.id}: {safe_msg}]"
        await _update_message_content(container, assistant_message_id, conversation_id, stored_text)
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
    try:
        _triage, selected = await container.router.preview_route(req)
    except RouteExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ROUTE_EXHAUSTED",
                "message": exc.message,
                "details": {"reasons": exc.reasons},
            },
        ) from exc

    now = utc_now_iso()
    conv_id = req.conversation_id
    user_msg_id = uuid4().hex
    assistant_msg_id = uuid4().hex

    conn = await container.db.open_connection()
    try:
        if conv_id:
            cur = await conn.execute("SELECT id FROM conversations WHERE id = ?;", (conv_id,))
            existing = await cur.fetchone()
            await cur.close()
            if existing is None:
                raise HTTPException(status_code=404, detail=f"Conversation {conv_id!r} not found")
        else:
            conv_id = uuid4().hex
            auto_title = req.prompt.strip().splitlines()[0][:64] or "Новый диалог"
            await conn.execute(
                """
                INSERT INTO conversations (id, project_id, title, cost_preference, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (conv_id, req.project_id, auto_title, req.cost_preference.value, now, now),
            )

        await conn.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, created_at)
            VALUES (?, ?, 'user', ?, ?);
            """,
            (user_msg_id, conv_id, req.prompt, now),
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
        escalated_from_receipt_id=escalated_from_receipt_id,
    )

    await container.ws_hub.broadcast(
        WsDirection.SERVER_TO_CLIENT,
        WsEventType.CHAT_RECEIPT,
        {
            "receipt_id": receipt.id,
            "conversation_id": conv_id,
            "message_id": assistant_msg_id,
            "block_id": receipt.block_id.value,
            "category_id": receipt.category_id,
            "category_slug": receipt.category_slug,
            "complexity": receipt.complexity,
            "execution_mode": receipt.execution_mode.value,
            "provider_id": receipt.provider_id,
            "model_id": receipt.model_id,
            "contour": receipt.contour.value,
            "cost_tier": receipt.cost_tier.value,
            "proxy_policy_applied": receipt.proxy_policy_applied.value,
            "egress_country": receipt.egress_country,
            "activated_skills": receipt.activated_skills,
            "obsidian_chunks_count": receipt.obsidian_chunks_count,
            "estimated_cost_usd": receipt.estimated_cost_usd,
            "estimated_cost_rub": receipt.estimated_cost_rub,
            "decision_reason": receipt.decision_reason,
            "escalation_targets": receipt.escalation_targets,
        },
    )

    task = asyncio.create_task(
        _stream_chat_task(
            container=container,
            conversation_id=conv_id,
            assistant_message_id=assistant_msg_id,
            selected=selected,
            receipt=receipt,
            escalated=escalated_from_receipt_id is not None,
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
        triage, selected = await container.router.preview_route(req)
    except RouteExhaustedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ROUTE_EXHAUSTED",
                "message": exc.message,
                "details": {"reasons": exc.reasons},
            },
        ) from exc

    receipt = RoutingReceipt(
        id="preview",
        block_id=triage.block_id,
        category_id=triage.category_id,
        category_slug=triage.category_slug,
        complexity=triage.complexity,
        execution_mode=triage.execution_mode,
        provider_id=selected.provider.id,
        model_id=selected.model.id,
        contour=selected.provider.contour,
        cost_tier=selected.model.cost_tier,
        proxy_policy_applied=selected.provider.proxy_policy,
        egress_country=selected.egress_country,
        activated_skills=triage.skills,
        obsidian_chunks_count=0,
        estimated_cost_usd=0.0,
        estimated_cost_rub=0.0,
        decision_reason=selected.decision_reason,
        escalation_targets=selected.escalation_targets,
    )
    return TriagePreviewResponse(
        triage=triage.model_dump(mode="json"),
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
        m_cur = await conn.execute(
            """
            SELECT content FROM messages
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
        import json

        targets = json.loads(str(rec["escalation_targets_json"] or "[]"))
        if targets:
            target_model = str(targets[0])

    req = ChatPromptRequest(
        conversation_id=conv_id,
        prompt=str(msg_row["content"]),
        cost_preference=CostPreference.QUALITY_FIRST,
        explicit_model_id=target_model,
    )
    return await _start_completion(
        container=container,
        req=req,
        escalated_from_receipt_id=str(rec["id"]),
    )
