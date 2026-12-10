"""Chat triage, completion streaming via WebSocket, generation stop, and 1-click escalation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import AppContainer, ContainerDep
from app.core.dlp_guard import scrub_secrets_for_egress, should_apply_dlp
from app.core.models import (
    AuditSeverity,
    ChatPromptRequest,
    CircuitState,
    Contour,
    CostPreference,
    CostTier,
    ExecutionMode,
    McpToolCallRequest,
    MegapromptDeconstruction,
    MegapromptPrepareRequest,
    MegapromptPrepareResponse,
    ProviderModel,
    ProviderStatus,
    ProxyPolicy,
    RoutingReceipt,
    TriageSource,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import PathSecurityError
from app.memory.embeddings import estimate_tokens
from app.network.proxy_router import classify_proxy_network_error
from app.providers.base import ProviderCallError
from app.providers.direct_api import DirectApiAdapter
from app.router.stage1_router import RouteExhaustedError, SelectedRoute
from app.services.translator import is_native_russian_model
from app.web_bridge.arbiter import WebBridgeProviderAdapter

_INLINE_MCP_MENTION_RE = re.compile(
    r"(?:^|\s)@mcp:([a-zA-Z0-9_.\-:]+)(?:\((\{.*?\})\))?",
    re.DOTALL,
)


def _extract_mcp_mentions(
    prompt: str,
    explicit_tools: list[str] | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    mentions: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    for match in _INLINE_MCP_MENTION_RE.finditer(prompt):
        name = match.group(1).strip()
        raw_json = match.group(2)
        args: dict[str, Any] = {}
        if raw_json:
            with contextlib.suppress(json.JSONDecodeError):
                parsed = json.loads(raw_json)
                if isinstance(parsed, dict):
                    args = parsed
        key = f"{name}:{json.dumps(args, sort_keys=True)}"
        if name and key not in seen:
            seen.add(key)
            mentions.append((name, args))
    for item in explicit_tools or []:
        clean = item.strip()
        if clean and not any(m[0] == clean for m in mentions):
            mentions.append((clean, {}))
    return mentions


def _extract_mcp_result_text(content: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for blk in content:
        if isinstance(blk, dict):
            if isinstance(blk.get("text"), str):
                parts.append(blk["text"])
            else:
                parts.append(json.dumps(blk, ensure_ascii=False))
        else:
            parts.append(str(blk))
    return "\n".join(p for p in parts if p).strip()


def _merge_openai_tool_calls_delta(
    acc: dict[int, dict[str, Any]],
    deltas: list[dict[str, Any]],
) -> None:
    for item in deltas:
        idx = int(item.get("index", 0) or 0)
        entry = acc.setdefault(
            idx,
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            },
        )
        if item.get("id"):
            entry["id"] = str(item["id"])
        fn = item.get("function")
        if isinstance(fn, dict):
            if fn.get("name"):
                entry["function"]["name"] = str(fn["name"])
            if fn.get("arguments"):
                entry["function"]["arguments"] += str(fn["arguments"])


def _should_scrub_mcp_output(
    *,
    provider: ProviderStatus,
    model: ProviderModel,
    dlp_enabled: bool,
    dlp_allow_paid_zero_retention: bool,
) -> tuple[bool, str]:
    apply_dlp, reason = should_apply_dlp(
        provider,
        model,
        dlp_enabled=dlp_enabled,
        dlp_allow_paid_zero_retention=dlp_allow_paid_zero_retention,
    )
    if apply_dlp:
        return True, reason
    origin = (model.origin_country or provider.origin_country or "").strip().upper()
    if provider.contour != Contour.LOCAL_RUNTIME and origin != "LOCAL" and model.is_free:
        return True, "free_cloud_mcp_mandatory_dlp"
    return False, reason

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
        "translation_applied": receipt.translation_applied,
        "translation_engine": receipt.translation_engine,
        "translation_provider": receipt.translation_provider,
        "translation_direction": receipt.translation_direction,
        "translation_tokens_saved": receipt.translation_tokens_saved,
        "translation_round_trip": receipt.translation_round_trip,
        "translation_skipped_reason": receipt.translation_skipped_reason,
        "dlp_redacted_count": receipt.dlp_redacted_count,
        "transport_used": receipt.transport_used,
        "arbiter_reason": receipt.arbiter_reason,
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
        if cand.provider.contour == Contour.WEB_HANDOFF:
            plan = await container.channel_arbiter.choose_web_transport_by_id(cand.provider.id)
            if plan.routing_transport is None:
                continue
        else:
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
    translated_user_prompt: str | None = None,
    round_trip_translate: bool = False,
    mcp_tool_entries: list[dict[str, Any]] | None = None,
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
    first_token_ms: float | None = None
    used_key_slot: str | None = None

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

                dispatch_history = [dict(item) for item in history]
                if (
                    translated_user_prompt is not None
                    and not is_native_russian_model(
                        current_route.provider.id,
                        current_route.model,
                        current_route.provider,
                    )
                ):
                    for idx in range(len(dispatch_history) - 1, -1, -1):
                        if dispatch_history[idx].get("role") == "user":
                            dispatch_history[idx]["content"] = translated_user_prompt
                            break

                route_dlp, _dlp_reason = should_apply_dlp(
                    current_route.provider,
                    current_route.model,
                    dlp_enabled=container.settings.dlp_enabled,
                    dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
                )
                if route_dlp:
                    for item in dispatch_history:
                        res = scrub_secrets_for_egress(str(item.get("content") or ""))
                        if res.redacted_count > 0:
                            item["content"] = res.text

                attempt_t0 = time.perf_counter()
                first_token_ms = None
                used_key_slot = None
                if isinstance(adapter, WebBridgeProviderAdapter):
                    stream_iter = adapter.stream_chat(
                        provider=current_route.provider,
                        model_slug=current_route.model.model_slug,
                        messages=dispatch_history,
                        conversation_id=conversation_id,
                        message_id=assistant_message_id,
                    )
                else:
                    stream_iter = None

                mcp_egress_dlp, mcp_dlp_reason = _should_scrub_mcp_output(
                    provider=current_route.provider,
                    model=current_route.model,
                    dlp_enabled=container.settings.dlp_enabled,
                    dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
                )
                model_supports_tools = bool(
                    current_route.model.supports_tools
                    or "tool_use" in current_route.model.modalities
                )
                use_mcp_tool_loop = (
                    isinstance(adapter, DirectApiAdapter)
                    and bool(mcp_tool_entries)
                    and model_supports_tools
                )

                try:
                    if use_mcp_tool_loop and isinstance(adapter, DirectApiAdapter):
                        openai_tools = [entry["openai_tool"] for entry in (mcp_tool_entries or [])]
                        tool_lookup = {
                            str(entry["function_name"]): entry["tool_info"]
                            for entry in (mcp_tool_entries or [])
                        }
                        loop_messages: list[dict[str, Any]] = [dict(item) for item in dispatch_history]
                        for _round_idx in range(4):
                            tool_calls_acc: dict[int, dict[str, Any]] = {}
                            round_text_parts: list[str] = []
                            async for chunk in adapter.stream_chat(
                                provider=current_route.provider,
                                model_slug=current_route.model.model_slug,
                                messages=dispatch_history,
                                raw_openai_messages=loop_messages,
                                tools=openai_tools,
                                tool_choice="auto",
                            ):
                                if chunk.tool_calls_delta:
                                    _merge_openai_tool_calls_delta(tool_calls_acc, chunk.tool_calls_delta)
                                if chunk.delta_text:
                                    if first_token_ms is None:
                                        first_token_ms = round((time.perf_counter() - attempt_t0) * 1000.0, 2)
                                    accumulated.append(chunk.delta_text)
                                    round_text_parts.append(chunk.delta_text)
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
                                if chunk.ttft_ms is not None:
                                    first_token_ms = chunk.ttft_ms
                                if chunk.key_slot_used is not None:
                                    used_key_slot = chunk.key_slot_used
                                if chunk.prompt_tokens is not None:
                                    prompt_tokens += chunk.prompt_tokens
                                if chunk.completion_tokens is not None:
                                    completion_tokens += chunk.completion_tokens
                                if chunk.reasoning_tokens is not None:
                                    reasoning_tokens += chunk.reasoning_tokens

                            if not tool_calls_acc:
                                break

                            ordered_calls = [tool_calls_acc[idx] for idx in sorted(tool_calls_acc)]
                            loop_messages.append(
                                {
                                    "role": "assistant",
                                    "content": "".join(round_text_parts) or None,
                                    "tool_calls": ordered_calls,
                                }
                            )
                            for tc in ordered_calls:
                                fn_meta = tc.get("function") or {}
                                fn_name = str(fn_meta.get("name") or "")
                                raw_fn_args = str(fn_meta.get("arguments") or "{}")
                                try:
                                    parsed_args = json.loads(raw_fn_args) if raw_fn_args.strip() else {}
                                    if not isinstance(parsed_args, dict):
                                        parsed_args = {}
                                except json.JSONDecodeError:
                                    parsed_args = {}

                                target_tool = tool_lookup.get(fn_name)
                                if target_tool is None or not target_tool.server_id:
                                    tool_out_text = f"MCP tool {fn_name!r} is unavailable or disabled."
                                else:
                                    try:
                                        mcp_res = await container.mcp_client_manager.call_tool(
                                            server_id=target_tool.server_id,
                                            body=McpToolCallRequest(
                                                tool_name=target_tool.name,
                                                arguments=parsed_args,
                                            ),
                                        )
                                        if mcp_res.status == "APPROVAL_REQUIRED":
                                            tool_out_text = (
                                                f"[APPROVAL_REQUIRED approval_id={mcp_res.approval_id}] "
                                                f"Tool {target_tool.server_name}.{target_tool.name} awaits HITL approval."
                                            )
                                        else:
                                            tool_out_text = _extract_mcp_result_text(mcp_res.content) or "{}"
                                    except Exception as mcp_exc:
                                        tool_out_text = f"MCP tool error: {container.redactor.redact(str(mcp_exc))}"

                                if mcp_egress_dlp:
                                    mcp_scrub = scrub_secrets_for_egress(tool_out_text)
                                    if mcp_scrub.redacted_count > 0:
                                        tool_out_text = mcp_scrub.text
                                        await container.audit.log_event(
                                            event_type="DLP_SECRET_REDACTED",
                                            actor="dlp_guard",
                                            severity=AuditSeverity.WARN,
                                            target_type="provider",
                                            target_id=current_route.provider.id,
                                            payload={
                                                "source": "mcp_tool_loop",
                                                "tool_name": fn_name,
                                                "model_id": current_route.model.id,
                                                "redacted_count": mcp_scrub.redacted_count,
                                                "categories": mcp_scrub.matched_categories,
                                                "policy_reason": mcp_dlp_reason,
                                            },
                                        )
                                        conn_dlp = await container.db.open_connection()
                                        try:
                                            await conn_dlp.execute(
                                                "UPDATE routing_receipts SET dlp_redacted_count = dlp_redacted_count + ? WHERE id = ?;",
                                                (mcp_scrub.redacted_count, active_receipt.id),
                                            )
                                            await conn_dlp.commit()
                                        finally:
                                            await conn_dlp.close()

                                loop_messages.append(
                                    {
                                        "role": "tool",
                                        "tool_call_id": str(tc.get("id") or f"call_{fn_name}"),
                                        "name": fn_name,
                                        "content": tool_out_text,
                                    }
                                )
                    else:
                        if stream_iter is None:
                            stream_iter = adapter.stream_chat(
                                provider=current_route.provider,
                                model_slug=current_route.model.model_slug,
                                messages=dispatch_history,
                            )
                        async for chunk in stream_iter:
                            if chunk.delta_text:
                                if first_token_ms is None:
                                    first_token_ms = round((time.perf_counter() - attempt_t0) * 1000.0, 2)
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
                            if chunk.ttft_ms is not None:
                                first_token_ms = chunk.ttft_ms
                            if chunk.key_slot_used is not None:
                                used_key_slot = chunk.key_slot_used
                            if chunk.prompt_tokens is not None:
                                prompt_tokens = chunk.prompt_tokens
                            if chunk.completion_tokens is not None:
                                completion_tokens = chunk.completion_tokens
                            if chunk.reasoning_tokens is not None:
                                reasoning_tokens = chunk.reasoning_tokens
                except ProviderCallError:
                    raise
                except Exception as raw_net_exc:
                    is_rec, diag_code, diag_msg = classify_proxy_network_error(
                        raw_net_exc,
                        using_proxy=current_route.provider.proxy_policy != ProxyPolicy.DIRECT,
                    )
                    if is_rec:
                        raise ProviderCallError(
                            diag_msg,
                            error_code=diag_code,
                            is_network_error=True,
                        ) from raw_net_exc
                    raise

                if isinstance(adapter, WebBridgeProviderAdapter):
                    wb_meta = adapter.last_execution_meta.pop(assistant_message_id, None)
                    if isinstance(wb_meta, dict):
                        actual_tr = wb_meta.get("transport_used")
                        actual_arb = wb_meta.get("arbiter_reason")
                        if actual_tr in {"web_extension", "web_playwright"} and (
                            actual_tr != active_receipt.transport_used
                            or actual_arb != active_receipt.arbiter_reason
                        ):
                            conn_tr = await container.db.open_connection()
                            try:
                                await conn_tr.execute(
                                    "UPDATE routing_receipts SET transport_used = ?, arbiter_reason = ? WHERE id = ?;",
                                    (actual_tr, actual_arb, active_receipt.id),
                                )
                                await conn_tr.commit()
                            finally:
                                await conn_tr.close()
                            active_receipt = active_receipt.model_copy(
                                update={
                                    "transport_used": actual_tr,
                                    "arbiter_reason": actual_arb,
                                }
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
                break
            except ProviderCallError as exc:
                safe_msg = container.redactor.redact(exc.message)
                with contextlib.suppress(Exception):
                    await container.catalog_sync.record_model_telemetry(
                        current_route.model.id,
                        ttft_ms=None,
                        success=False,
                    )
                failed_providers.add(current_route.provider.id)
                if exc.error_code not in {
                    "CIRCUIT_OPEN",
                    "QUOTA_EXHAUSTED",
                    "CAPTCHA_REQUIRED",
                    "LOGIN_REQUIRED",
                }:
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
        final_content_override: str | None = None
        if (
            translated_user_prompt is not None
            and round_trip_translate
            and full_text.strip()
            and not is_native_russian_model(
                active_route.provider.id,
                active_route.model,
                active_route.provider,
            )
        ):
            try:
                back_res = await container.translator_service.translate_code_safe(
                    full_text,
                    direction="en->ru",
                )
                if back_res.translated_text.strip():
                    full_text = back_res.translated_text
                    final_content_override = full_text
            except Exception:
                # Keep original model response cleanly if reverse translation fails
                pass

        latency_ms = int((time.perf_counter() - t0) * 1000)

        await _update_message_content(container, assistant_message_id, conversation_id, full_text)
        await container.circuit_breaker.record_success(active_route.provider.id)
        with contextlib.suppress(Exception):
            await container.catalog_sync.record_model_telemetry(
                active_route.model.id,
                ttft_ms=first_token_ms,
                success=True,
            )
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
            key_slot=used_key_slot,
        )

        completed_payload: dict[str, Any] = {
            "conversation_id": conversation_id,
            "message_id": assistant_message_id,
            "finish_reason": "stop",
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "cost_usd": usage.cost_usd,
            "cost_rub": usage.cost_rub,
            "latency_ms": latency_ms,
        }
        if final_content_override is not None:
            completed_payload["final_content"] = final_content_override

        await container.ws_hub.broadcast(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.CHAT_COMPLETED,
            completed_payload,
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

    dlp_active, dlp_reason = should_apply_dlp(
        selected.provider,
        selected.model,
        dlp_enabled=container.settings.dlp_enabled,
        dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
    )
    prompt_for_egress = req.prompt
    system_prompt_for_egress = assembled.system_prompt
    dlp_redacted_count = 0
    if dlp_active:
        p_scrub = scrub_secrets_for_egress(req.prompt)
        s_scrub = scrub_secrets_for_egress(assembled.system_prompt)
        dlp_redacted_count = p_scrub.redacted_count + s_scrub.redacted_count
        if p_scrub.redacted_count > 0:
            prompt_for_egress = p_scrub.text
        if s_scrub.redacted_count > 0:
            system_prompt_for_egress = s_scrub.text
        if dlp_redacted_count > 0:
            categories = list(dict.fromkeys([*p_scrub.matched_categories, *s_scrub.matched_categories]))
            await container.audit.log_event(
                event_type="DLP_SECRET_REDACTED",
                actor="dlp_guard",
                severity=AuditSeverity.WARN,
                target_type="provider",
                target_id=selected.provider.id,
                payload={
                    "model_id": selected.model.id,
                    "redacted_count": dlp_redacted_count,
                    "categories": categories,
                    "policy_reason": dlp_reason,
                },
            )

    active_mcp_tools = await container.mcp_client_manager.get_active_chat_tools()
    mcp_mentions = _extract_mcp_mentions(req.prompt, req.mentioned_mcp_tools)
    model_supports_tools = bool(
        selected.model.supports_tools or "tool_use" in selected.model.modalities
    )
    mcp_dlp_active, mcp_dlp_reason = _should_scrub_mcp_output(
        provider=selected.provider,
        model=selected.model,
        dlp_enabled=container.settings.dlp_enabled,
        dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
    )
    if active_mcp_tools and (mcp_mentions or model_supports_tools):
        mcp_lookup_by_ref: dict[str, Any] = {}
        for entry in active_mcp_tools:
            t_info = entry["tool_info"]
            mcp_lookup_by_ref.setdefault(t_info.name.lower(), t_info)
            if t_info.server_name:
                mcp_lookup_by_ref[f"{t_info.server_name}:{t_info.name}".lower()] = t_info
                mcp_lookup_by_ref[f"{t_info.server_name}.{t_info.name}".lower()] = t_info
            if t_info.id:
                mcp_lookup_by_ref[t_info.id.lower()] = t_info

        mcp_context_sections: list[str] = []
        if mcp_mentions:
            cleaned_query = _INLINE_MCP_MENTION_RE.sub("", req.prompt).strip()
            for mentioned_ref, parsed_args in mcp_mentions:
                matched_tool = mcp_lookup_by_ref.get(mentioned_ref.lower())
                if matched_tool is None or not matched_tool.server_id:
                    continue
                resolved_args = dict(parsed_args)
                if not resolved_args and cleaned_query:
                    props = (matched_tool.input_schema or {}).get("properties") or {}
                    for cand_key in ("query", "text", "input", "prompt", "message", "path"):
                        if cand_key in props:
                            resolved_args[cand_key] = cleaned_query
                            break
                try:
                    call_res = await container.mcp_client_manager.call_tool(
                        server_id=matched_tool.server_id,
                        body=McpToolCallRequest(
                            tool_name=matched_tool.name,
                            arguments=resolved_args,
                        ),
                    )
                    if call_res.status == "APPROVAL_REQUIRED":
                        raw_tool_text = (
                            f"[APPROVAL_REQUIRED approval_id={call_res.approval_id}] "
                            f"MCP tool {matched_tool.server_name}.{matched_tool.name} awaits HITL approval."
                        )
                    else:
                        raw_tool_text = _extract_mcp_result_text(call_res.content) or "{}"
                except Exception as mcp_exc:
                    raw_tool_text = f"MCP tool execution error: {container.redactor.redact(str(mcp_exc))}"

                if mcp_dlp_active:
                    scrub_res = scrub_secrets_for_egress(raw_tool_text)
                    if scrub_res.redacted_count > 0:
                        raw_tool_text = scrub_res.text
                        dlp_redacted_count += scrub_res.redacted_count
                        await container.audit.log_event(
                            event_type="DLP_SECRET_REDACTED",
                            actor="dlp_guard",
                            severity=AuditSeverity.WARN,
                            target_type="provider",
                            target_id=selected.provider.id,
                            payload={
                                "source": "mcp_mention",
                                "tool_name": matched_tool.name,
                                "model_id": selected.model.id,
                                "redacted_count": scrub_res.redacted_count,
                                "categories": scrub_res.matched_categories,
                                "policy_reason": mcp_dlp_reason,
                            },
                        )

                mcp_context_sections.append(
                    f"### MCP Tool `{matched_tool.server_name}.{matched_tool.name}` Output\n{raw_tool_text}"
                )

        if model_supports_tools:
            tool_lines = [
                f"- `{entry['function_name']}` ({entry['tool_info'].server_name}): {entry['tool_info'].description}"
                for entry in active_mcp_tools[:20]
            ]
            mcp_context_sections.append(
                "### Active MCP Tools\n" + "\n".join(tool_lines)
            )

        if mcp_context_sections:
            addition = "\n\n[MCP Hub Context]\n" + "\n\n".join(mcp_context_sections)
            system_prompt_for_egress = (
                f"{system_prompt_for_egress}{addition}" if system_prompt_for_egress else addition.strip()
            )

    tr_cfg = container.translator_service.config
    effective_round_trip = (
        req.translation_round_trip
        if req.translation_round_trip is not None
        else tr_cfg.round_trip
    )
    translated_user_prompt: str | None = None
    translation_applied = False
    translation_engine: str | None = None
    translation_provider: str | None = None
    translation_direction: str | None = None
    translation_tokens_saved = 0
    translation_skipped_reason: str | None = None

    should_translate, skip_reason = container.router.resolve_translation_plan(
        prompt=prompt_for_egress,
        selected=selected,
        translator_enabled=tr_cfg.enabled,
        explicit_override=req.translation_enabled,
    )
    if skip_reason == "native_russian_model":
        translation_skipped_reason = skip_reason
        translation_direction = "none"
    elif should_translate:
        tr_res = await container.translator_service.translate_code_safe(
            prompt_for_egress,
            direction="ru->en",
        )
        translation_engine = tr_res.engine_used
        translation_provider = tr_res.provider_used
        if tr_res.applied:
            translated_user_prompt = tr_res.translated_text
            translation_applied = True
            translation_direction = "ru->en->ru" if effective_round_trip else "ru->en"
            translation_tokens_saved = tr_res.tokens_saved
        elif tr_res.translated_text != prompt_for_egress:
            translated_user_prompt = tr_res.translated_text

    if dlp_redacted_count > 0 and translated_user_prompt is None and prompt_for_egress != req.prompt:
        translated_user_prompt = prompt_for_egress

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
        translation_applied=translation_applied,
        translation_engine=translation_engine,
        translation_provider=translation_provider,
        translation_direction=translation_direction,
        translation_tokens_saved=translation_tokens_saved,
        translation_round_trip=effective_round_trip if translation_applied else False,
        translation_skipped_reason=translation_skipped_reason,
        dlp_redacted_count=dlp_redacted_count,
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
            system_prompt=system_prompt_for_egress,
            translated_user_prompt=translated_user_prompt,
            round_trip_translate=effective_round_trip if translation_applied else False,
            mcp_tool_entries=active_mcp_tools if model_supports_tools else None,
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
        transport_used=selected.transport_used,
        arbiter_reason=selected.arbiter_reason,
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


def _extract_json_object(raw: str) -> str:
    text = raw.strip()
    if "```" in text:
        parts = text.split("```")
        for part in parts:
            cleaned = part.strip()
            if cleaned.startswith("json"):
                cleaned = cleaned[4:].strip()
            if cleaned.startswith("{") and "}" in cleaned:
                text = cleaned
                break
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


def _pick_megaprompt_pair(
    providers: list[ProviderStatus],
) -> tuple[tuple[ProviderStatus | None, str], tuple[ProviderStatus | None, str]]:
    candidates: list[tuple[ProviderStatus, ProviderModel, bool]] = []
    for provider in providers:
        if not provider.enabled:
            continue
        if provider.circuit_state == CircuitState.OPEN:
            continue
        if provider.contour not in {Contour.DIRECT_API, Contour.LOCAL_RUNTIME} and provider.id != "mock":
            continue
        live_ready = provider.id != "mock" and (
            provider.contour != Contour.DIRECT_API or provider.has_secret
        )
        for model in provider.models:
            if not model.enabled:
                continue
            if model.modalities and "text" not in model.modalities and "code" not in model.modalities:
                continue
            candidates.append((provider, model, live_ready))

    if not candidates:
        return (None, "mock/mock-eco"), (None, "mock/mock-flagship")

    eco_order = {
        CostTier.LOCAL_FREE: 0,
        CostTier.CHEAP_API: 1,
        CostTier.SUBSCRIPTION: 2,
        CostTier.FLAGSHIP_API: 3,
    }
    architect_order = {
        CostTier.FLAGSHIP_API: 0,
        CostTier.SUBSCRIPTION: 1,
        CostTier.CHEAP_API: 2,
        CostTier.LOCAL_FREE: 3,
    }
    decon_p, decon_m, _ = min(
        candidates,
        key=lambda item: (0 if item[2] else 1, eco_order.get(item[1].cost_tier, 9), item[1].id),
    )
    arch_p, arch_m, _ = min(
        candidates,
        key=lambda item: (0 if item[2] else 1, architect_order.get(item[1].cost_tier, 9), item[1].id),
    )
    return (decon_p, decon_m.id), (arch_p, arch_m.id)


async def _run_megaprompt_llm_step(
    *,
    container: AppContainer,
    provider: ProviderStatus | None,
    model_id: str,
    system_prompt: str,
    user_prompt: str,
    timeout_sec: float = 18.0,
) -> str | None:
    if provider is None or provider.id == "mock":
        return None
    if provider.contour == Contour.DIRECT_API and not provider.has_secret:
        return None
    adapter = container.registry.resolve_adapter(provider)
    if adapter is None:
        return None

    model_slug = model_id
    for candidate in provider.models:
        if candidate.id == model_id:
            model_slug = candidate.model_slug
            break

    async def _collect() -> str:
        chunks: list[str] = []
        async for chunk in adapter.stream_chat(
            provider=provider,
            model_slug=model_slug,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        ):
            if chunk.delta_text and not chunk.is_reasoning:
                chunks.append(chunk.delta_text)
        return "".join(chunks).strip()

    try:
        text = await asyncio.wait_for(_collect(), timeout=timeout_sec)
        return text or None
    except Exception:
        return None


def _build_offline_deconstruction(
    *,
    req: MegapromptPrepareRequest,
    category_slug: str,
    complexity: int,
    project_name: str | None,
    obsidian_titles: list[str],
    attached_files: list[str],
    activated_skills: list[str],
) -> MegapromptDeconstruction:
    clean_prompt = " ".join(req.prompt.strip().split())
    goal = clean_prompt if len(clean_prompt) <= 220 else f"{clean_prompt[:217].rstrip()}..."
    constraints = [
        "Сохранить совместимость существующих контрактов и не затрагивать несвязанные модули.",
        "Соблюдать требования безопасности (без утечки секретов, при строгой валидации путей и входов).",
    ]
    if complexity >= 3:
        constraints.append("Разбить решение на проверяемые атомарные шаги и зафиксировать верификацию.")

    hidden_requirements = [
        "Обработать граничные случаи, ошибки ввода и пустые состояния.",
        "Проверить согласованность типов/схем и подготовить краткий отчёт по результатам.",
    ]
    if attached_files:
        hidden_requirements.append(
            f"Опереться на фактическое содержимое прикреплённых файлов ({len(attached_files)} шт.) без домыслов."
        )
    if obsidian_titles:
        hidden_requirements.append(
            f"Учесть проектные заметки и решения из Obsidian ({len(obsidian_titles)} шт.)."
        )

    quality_criteria = [
        f"Решение полностью закрывает исходную цель в домене `{category_slug}`.",
        "Код / ответ структурирован, воспроизводим и проверен без регрессий.",
    ]
    if activated_skills:
        quality_criteria.append(
            f"Учтены инструкции активированных скиллов: {', '.join(activated_skills)}."
        )

    context_parts: list[str] = []
    if project_name:
        context_parts.append(f"Проект: {project_name}")
    if obsidian_titles:
        context_parts.append(f"Obsidian: {', '.join(obsidian_titles[:4])}")
    if attached_files:
        context_parts.append(f"Файлы: {', '.join(attached_files[:4])}")
    if activated_skills:
        context_parts.append(f"Скиллы: {', '.join(activated_skills[:4])}")
    context_summary = " | ".join(context_parts) or "Локальный контекст без внешних ссылок"

    return MegapromptDeconstruction(
        goal=goal,
        constraints=constraints,
        hidden_requirements=hidden_requirements,
        quality_criteria=quality_criteria,
        context_summary=context_summary,
    )


def _format_offline_megaprompt(
    *,
    original_prompt: str,
    decon: MegapromptDeconstruction,
    obsidian_titles: list[str],
    attached_files: list[str],
    activated_skills: list[str],
) -> str:
    lines: list[str] = [
        f"# Задача\n{original_prompt.strip()}",
        f"## 1. Цель\n{decon.goal}",
        f"## 2. Контекст\n{decon.context_summary}",
    ]
    if obsidian_titles or attached_files or activated_skills:
        refs_lines: list[str] = []
        if obsidian_titles:
            refs_lines.append(f"- Заметки Obsidian: {', '.join(obsidian_titles)}")
        if attached_files:
            refs_lines.append(f"- Прикреплённые файлы: {', '.join(attached_files)}")
        if activated_skills:
            refs_lines.append(f"- Активированные скиллы: {', '.join(activated_skills)}")
        lines.append("\n".join(refs_lines))

    lines.append(
        "## 3. Ограничения и скрытые требования\n"
        + "\n".join(f"- {item}" for item in [*decon.constraints, *decon.hidden_requirements])
    )
    lines.append(
        "## 4. Пошаговый план исполнения\n"
        "1. Изучи релевантный контекст, контракты и указанные файлы без предположений.\n"
        "2. Реализуй решение минимальными чистыми изменениями, соблюдая все ограничения.\n"
        "3. Проверь граничные случаи, корректность типов и критерии приёмки."
    )
    lines.append(
        "## 5. Критерии приёмки\n"
        + "\n".join(f"- [ ] {item}" for item in decon.quality_criteria)
    )
    return "\n\n".join(lines).strip()


@router.post("/megaprompt/prepare", response_model=MegapromptPrepareResponse)
async def prepare_megaprompt(
    req: MegapromptPrepareRequest,
    container: ContainerDep,
) -> MegapromptPrepareResponse:
    """Two-step Megaprompt architect: Deconstructor (Eco/Balanced) -> Prompt Architect (Balanced/Flagship)."""
    t0 = time.perf_counter()

    conv_project_id = req.project_id
    if req.conversation_id and conv_project_id is None:
        conn_check = await container.db.open_connection()
        try:
            cur = await conn_check.execute(
                "SELECT project_id FROM conversations WHERE id = ?;",
                (req.conversation_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn_check.close()
        if row is not None and row["project_id"]:
            conv_project_id = str(row["project_id"])

    chat_req = ChatPromptRequest(
        conversation_id=req.conversation_id,
        project_id=conv_project_id,
        prompt=req.prompt,
        mentioned_files=req.mentioned_files,
        mentioned_obsidian_notes=req.mentioned_obsidian_notes,
        mentioned_skills=req.mentioned_skills,
    )

    try:
        assessment, _candidates, _reasons = await container.router.select_candidate_routes(
            chat_req,
            max_candidates=4,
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
            request=chat_req,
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

    providers = await container.registry.list_providers()
    (decon_provider, decon_model_id), (arch_provider, arch_model_id) = _pick_megaprompt_pair(providers)

    obsidian_titles = [ref.note_title or ref.rel_path for ref in assembled.obsidian_refs]
    used_llm = False

    # Step 1: Deconstructor (Eco / Balanced)
    decon = _build_offline_deconstruction(
        req=req,
        category_slug=assessment.triage.category_slug,
        complexity=assessment.triage.complexity,
        project_name=assembled.project_name,
        obsidian_titles=obsidian_titles,
        attached_files=assembled.attached_files,
        activated_skills=assembled.activated_skills,
    )
    step1_sys = (
        "You are the Level-1 Request Deconstructor. Extract structured engineering requirements "
        "from the user prompt and assembled project context. "
        'Reply ONLY with JSON matching {"goal": str, "constraints": [str], '
        '"hidden_requirements": [str], "quality_criteria": [str], "context_summary": str}.'
    )
    step1_user = json.dumps(
        {
            "user_prompt": req.prompt,
            "project_name": assembled.project_name,
            "obsidian_titles": obsidian_titles,
            "attached_files": assembled.attached_files,
            "activated_skills": assembled.activated_skills,
            "context_excerpt": assembled.system_prompt[:2500],
        },
        ensure_ascii=False,
    )
    step1_raw = await _run_megaprompt_llm_step(
        container=container,
        provider=decon_provider,
        model_id=decon_model_id,
        system_prompt=step1_sys,
        user_prompt=step1_user,
    )
    if step1_raw:
        with contextlib.suppress(Exception):
            parsed = json.loads(_extract_json_object(step1_raw))
            if isinstance(parsed, dict) and parsed.get("goal"):
                decon = MegapromptDeconstruction(
                    goal=str(parsed["goal"]),
                    constraints=[str(x) for x in parsed.get("constraints", []) if x],
                    hidden_requirements=[str(x) for x in parsed.get("hidden_requirements", []) if x],
                    quality_criteria=[str(x) for x in parsed.get("quality_criteria", []) if x],
                    context_summary=str(parsed.get("context_summary") or decon.context_summary),
                )
                used_llm = True

    # Step 2: Prompt Architect (Balanced / Flagship)
    step2_sys = (
        "You are a Senior Prompt Architect. Transform the original user prompt and deconstruction "
        "into a crisp, high-signal, executable specification (Megaprompt) ready for an autonomous model. "
        "Write in the same language as the user's request, preserve all factual file paths and Obsidian notes, "
        "and include Goal, Context, Constraints & Edge Cases, Step-by-Step Plan, and Acceptance Criteria."
    )
    step2_user = json.dumps(
        {
            "original_prompt": req.prompt,
            "deconstruction": decon.model_dump(mode="json"),
            "obsidian_notes": [ref.model_dump(mode="json") for ref in assembled.obsidian_refs],
            "attached_files": assembled.attached_files,
            "activated_skills": assembled.activated_skills,
            "context_excerpt": assembled.system_prompt[:3000],
        },
        ensure_ascii=False,
    )
    step2_raw = await _run_megaprompt_llm_step(
        container=container,
        provider=arch_provider,
        model_id=arch_model_id,
        system_prompt=step2_sys,
        user_prompt=step2_user,
    )
    if step2_raw:
        prepared_megaprompt = step2_raw
        used_llm = True
    else:
        prepared_megaprompt = _format_offline_megaprompt(
            original_prompt=req.prompt,
            decon=decon,
            obsidian_titles=obsidian_titles,
            attached_files=assembled.attached_files,
            activated_skills=assembled.activated_skills,
        )

    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    await container.audit.log_event(
        event_type="MEGAPROMPT_PREPARED",
        actor="chat_megaprompt",
        severity=AuditSeverity.INFO,
        target_type="conversation",
        target_id=req.conversation_id or "draft",
        payload={
            "deconstructor_model_id": decon_model_id,
            "architect_model_id": arch_model_id,
            "used_llm": used_llm,
            "obsidian_refs_count": len(assembled.obsidian_refs),
            "attached_files_count": len(assembled.attached_files),
            "latency_ms": latency_ms,
        },
    )

    return MegapromptPrepareResponse(
        original_prompt=req.prompt,
        deconstructor_model_id=decon_model_id,
        architect_model_id=arch_model_id,
        deconstruction=decon,
        prepared_megaprompt=prepared_megaprompt,
        obsidian_refs=assembled.obsidian_refs,
        attached_files=assembled.attached_files,
        used_llm=used_llm,
        latency_ms=latency_ms,
    )
