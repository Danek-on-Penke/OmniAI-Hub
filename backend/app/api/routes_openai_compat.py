"""Drop-in OpenAI-compatible API Gateway (/v1/models, /v1/chat/completions) for IDEs and bots."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AppContainer, ContainerDep
from app.core.dlp_guard import scrub_secrets_for_egress, should_apply_dlp
from app.core.models import (
    AuditSeverity,
    ChatPromptRequest,
    Contour,
    CostPreference,
    GatewayKeyInfo,
    ProxyPolicy,
)
from app.network.proxy_router import classify_proxy_network_error
from app.providers.base import ProviderCallError, StreamChunk
from app.providers.direct_api import DirectApiAdapter
from app.router.stage1_router import RouteExhaustedError, SelectedRoute
from app.web_bridge.arbiter import WebBridgeProviderAdapter

router = APIRouter(prefix="/v1", tags=["OpenAI Gateway"])

VIRTUAL_ROUTER_MODELS: tuple[tuple[str, str], ...] = (
    ("omni/auto", "OmniAI Smart Router (Balanced)"),
    ("omni/eco", "OmniAI Free-First Combiner (Eco)"),
    ("omni/max", "OmniAI Flagship Router (Max Quality)"),
    ("omni/code", "OmniAI Code Specialist Router"),
)


class OpenAIChatCompletionRequest(BaseModel):
    """Standard OpenAI /v1/chat/completions request schema with IDE compatibility."""

    model_config = ConfigDict(extra="allow")

    model: str = Field(default="omni/auto", min_length=1)
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False
    stream_options: dict[str, Any] | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any | None = None
    response_format: dict[str, Any] | None = None


def openai_error_response(
    status_code: int,
    *,
    message: str,
    error_type: str = "invalid_request_error",
    code: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": code,
            }
        },
    )


def _extract_content_text(raw_content: Any) -> tuple[str, bool]:
    """Normalize OpenAI string or content-parts array into text + vision flag."""
    if raw_content is None:
        return "", False
    if isinstance(raw_content, str):
        return raw_content, False
    if isinstance(raw_content, list):
        parts: list[str] = []
        has_vision = False
        for item in raw_content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                ptype = str(item.get("type") or "")
                if ptype in {"image_url", "input_image", "image"}:
                    has_vision = True
                elif "text" in item and item["text"] is not None:
                    parts.append(str(item["text"]))
        return "\n".join(parts), has_vision
    return str(raw_content), False


def _normalize_openai_messages(
    raw_messages: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], list[dict[str, Any]], str, bool]:
    """Build normalized text messages, cloned raw messages, triage prompt, and vision flag."""
    text_messages: list[dict[str, str]] = []
    cloned_raw: list[dict[str, Any]] = []
    has_vision = False
    last_user_prompt = ""

    for msg in raw_messages:
        role_raw = str(msg.get("role") or "user").strip().lower()
        norm_role = "system" if role_raw == "developer" else role_raw
        if norm_role not in {"system", "user", "assistant", "tool"}:
            norm_role = "user"

        text_val, msg_vision = _extract_content_text(msg.get("content"))
        if msg_vision:
            has_vision = True
        if norm_role == "user" and text_val.strip():
            last_user_prompt = text_val.strip()

        # For non-OpenAI fallback contours (Mock / Local / Web-Bridge), render tool role safely
        fallback_role = "user" if norm_role == "tool" else norm_role
        fallback_content = (
            f"[Tool Result]: {text_val}" if norm_role == "tool" and text_val else text_val
        )
        text_messages.append({"role": fallback_role, "content": fallback_content})

        raw_copy = dict(msg)
        if role_raw == "developer":
            raw_copy["role"] = "system"
        cloned_raw.append(raw_copy)

    if not last_user_prompt:
        combined = "\n".join(m["content"] for m in text_messages if m["content"].strip()).strip()
        last_user_prompt = combined or "Hello"

    return text_messages, cloned_raw, last_user_prompt, has_vision


def _scrub_messages_with_dlp(
    text_messages: list[dict[str, str]],
    raw_messages: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], list[dict[str, Any]], int]:
    """Run DLP Secret Scrubber across both normalized text messages and raw OpenAI message payloads."""
    total_redacted = 0
    scrubbed_text: list[dict[str, str]] = []
    for tm in text_messages:
        res = scrub_secrets_for_egress(tm.get("content", ""))
        total_redacted += res.redacted_count
        scrubbed_text.append({"role": tm["role"], "content": res.text})

    scrubbed_raw: list[dict[str, Any]] = []
    for rm in raw_messages:
        item = dict(rm)
        content = item.get("content")
        if isinstance(content, str):
            item["content"] = scrub_secrets_for_egress(content).text
        elif isinstance(content, list):
            new_parts: list[Any] = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    p_copy = dict(part)
                    p_copy["text"] = scrub_secrets_for_egress(p_copy["text"]).text
                    new_parts.append(p_copy)
                elif isinstance(part, str):
                    new_parts.append(scrub_secrets_for_egress(part).text)
                else:
                    new_parts.append(part)
            item["content"] = new_parts
        if isinstance(item.get("tool_calls"), list):
            new_tcs: list[Any] = []
            for tc in item["tool_calls"]:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    tc_copy = dict(tc)
                    fn_copy = dict(tc["function"])
                    if isinstance(fn_copy.get("arguments"), str):
                        fn_copy["arguments"] = scrub_secrets_for_egress(fn_copy["arguments"]).text
                    tc_copy["function"] = fn_copy
                    new_tcs.append(tc_copy)
                else:
                    new_tcs.append(tc)
            item["tool_calls"] = new_tcs
        scrubbed_raw.append(item)

    return scrubbed_text, scrubbed_raw, total_redacted


def _profile_to_cost_preference(profile: str) -> tuple[CostPreference, bool]:
    """Map virtual model or key default_profile to (CostPreference, is_code_specialist)."""
    p = profile.strip().lower()
    if p in {"eco", "eco_first", "omni/eco"}:
        return CostPreference.ECO_FIRST, False
    if p in {"max", "quality_first", "omni/max"}:
        return CostPreference.QUALITY_FIRST, False
    if p in {"local_only"}:
        return CostPreference.LOCAL_ONLY, False
    if p in {"code", "omni/code"}:
        return CostPreference.BALANCED, True
    return CostPreference.BALANCED, False


async def _resolve_requested_model(
    container: AppContainer,
    requested_model: str,
    gateway_key: GatewayKeyInfo | None,
) -> tuple[CostPreference, str | None, str | None, bool]:
    """Resolve virtual omni/* or <provider_id>/<model_slug> into router parameters."""
    clean = requested_model.strip()
    low = clean.lower()

    if low in {"omni/auto", "auto"}:
        base_prof = gateway_key.default_profile if gateway_key is not None else "balanced"
        pref, is_code = _profile_to_cost_preference(base_prof)
        return pref, None, None, is_code

    if low in {"omni/eco", "omni/max", "omni/code"}:
        pref, is_code = _profile_to_cost_preference(low)
        return pref, None, None, is_code

    providers = await container.registry.list_providers()
    prov_map = {p.id: p for p in providers}

    if "/" in clean:
        cand_prov, cand_slug = clean.split("/", 1)
        if cand_prov in prov_map:
            prov_obj = prov_map[cand_prov]
            has_exact = any(
                m.model_slug == cand_slug or m.id == clean for m in prov_obj.models
            )
            if has_exact or len(prov_obj.models) == 0:
                return CostPreference.BALANCED, cand_prov, f"{cand_prov}/{cand_slug}", False

    # Search across all active providers by full id or model_slug
    for prov in providers:
        if not prov.enabled:
            continue
        for m in prov.models:
            if m.id == clean or m.model_slug == clean:
                return CostPreference.BALANCED, prov.id, m.id, False

    # Search discovered_models table directly if not yet merged into provider.models
    conn = await container.db.open_connection()
    try:
        cur = await conn.execute(
            """
            SELECT provider_id, model_slug
            FROM discovered_models
            WHERE enabled = 1 AND (id = ? OR model_slug = ?)
            LIMIT 1;
            """,
            (clean, clean),
        )
        dm_row = await cur.fetchone()
        await cur.close()
        if dm_row is not None:
            dm_prov = str(dm_row["provider_id"])
            dm_slug = str(dm_row["model_slug"])
            return (
                CostPreference.BALANCED,
                dm_prov,
                f"{dm_prov}/{dm_slug}",
                False,
            )
    finally:
        await conn.close()

    if "/" in clean:
        cand_prov, cand_slug = clean.split("/", 1)
        if cand_prov in prov_map:
            return CostPreference.BALANCED, cand_prov, f"{cand_prov}/{cand_slug}", False

    raise LookupError(f"Model {requested_model!r} was not found in OmniAI Hub catalog.")


def _assemble_tool_calls(tool_call_deltas: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Merge streamed OpenAI tool_call delta fragments into complete tool_calls for stream=False."""
    by_index: dict[int, dict[str, Any]] = {}
    for batch in tool_call_deltas:
        for item in batch:
            idx = int(item.get("index") or 0)
            entry = by_index.setdefault(
                idx,
                {
                    "id": item.get("id") or f"call_{uuid4().hex[:16]}",
                    "type": item.get("type") or "function",
                    "function": {"name": "", "arguments": ""},
                },
            )
            if item.get("id"):
                entry["id"] = item["id"]
            fn = item.get("function")
            if isinstance(fn, dict):
                if fn.get("name"):
                    entry["function"]["name"] += str(fn["name"])
                if fn.get("arguments"):
                    entry["function"]["arguments"] += str(fn["arguments"])
    return [by_index[k] for k in sorted(by_index)]


async def _pick_next_gateway_fallback(
    container: AppContainer,
    remaining: list[SelectedRoute],
    *,
    failed_providers: set[str],
) -> tuple[int, SelectedRoute] | None:
    for offset, cand in enumerate(remaining):
        if cand.provider.id in failed_providers:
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


@router.get("/models")
async def list_openai_models(
    request: Request,
    container: ContainerDep,
) -> dict[str, Any]:
    """Return standard OpenAI /v1/models list including omni/* virtual routers and 500+ catalog."""
    gateway_key: GatewayKeyInfo | None = request.scope.get("omniai_gateway_key")
    allow_web = gateway_key.allow_web_bridge if gateway_key is not None else True
    created_ts = 1735689600

    seen_ids: set[str] = set()
    data: list[dict[str, Any]] = []

    for virt_id, virt_desc in VIRTUAL_ROUTER_MODELS:
        seen_ids.add(virt_id)
        data.append(
            {
                "id": virt_id,
                "object": "model",
                "created": created_ts,
                "owned_by": "omniai-hub",
                "description": virt_desc,
            }
        )

    # 1. Active catalog models from discovered_models
    conn = await container.db.open_connection()
    try:
        cur = await conn.execute(
            """
            SELECT dm.provider_id, dm.model_slug, dm.tier, dm.is_free, dm.context_length, p.contour
            FROM discovered_models dm
            JOIN providers p ON p.id = dm.provider_id
            WHERE dm.enabled = 1 AND p.enabled = 1
            ORDER BY dm.is_free DESC, dm.quality_rank DESC, dm.provider_id ASC, dm.model_slug ASC;
            """
        )
        dm_rows = list(await cur.fetchall())
        await cur.close()
    finally:
        await conn.close()

    for r in dm_rows:
        prov_id = str(r["provider_id"])
        if prov_id in {"mock", "mock_cli"} and not container.settings.is_mock_enabled:
            continue
        if str(r["contour"]) == Contour.WEB_HANDOFF.value and not allow_web:
            continue
        full_id = f"{prov_id}/{r['model_slug']}"
        if full_id in seen_ids:
            continue
        seen_ids.add(full_id)
        data.append(
            {
                "id": full_id,
                "object": "model",
                "created": created_ts,
                "owned_by": prov_id,
            }
        )

    # 2. Active registry models (including seeded providers and Web-Bridge adapters)
    providers = await container.registry.list_providers()
    for prov in providers:
        if not prov.enabled:
            continue
        if prov.id in {"mock", "mock_cli"} and not container.settings.is_mock_enabled:
            continue
        if prov.contour == Contour.CLI_AGENT_BRIDGE:
            continue
        if prov.contour == Contour.WEB_HANDOFF and not allow_web:
            continue
        for m in prov.models:
            if not m.enabled:
                continue
            full_id = f"{prov.id}/{m.model_slug}"
            if full_id in seen_ids:
                continue
            seen_ids.add(full_id)
            data.append(
                {
                    "id": full_id,
                    "object": "model",
                    "created": created_ts,
                    "owned_by": prov.id,
                }
            )

    # 3. Enabled Web-Bridge recipe models (when allow_web is enabled)
    if allow_web:
        adapters = await container.web_adapter_loader.list_adapters()
        for ad in adapters:
            if not ad.enabled:
                continue
            for wm in ad.models:
                full_id = f"{ad.id}/{wm.slug}"
                if full_id in seen_ids:
                    continue
                seen_ids.add(full_id)
                data.append(
                    {
                        "id": full_id,
                        "object": "model",
                        "created": created_ts,
                        "owned_by": ad.id,
                    }
                )

    return {"object": "list", "data": data}


@router.post("/chat/completions", response_model=None)
async def create_openai_chat_completion(
    req: OpenAIChatCompletionRequest,
    request: Request,
    container: ContainerDep,
) -> JSONResponse | StreamingResponse:
    """Execute OpenAI-compatible chat completion routed through Stage1Router, DLP, Multi-Key, and Self-Healing Proxy."""
    t0 = time.perf_counter()
    gateway_key: GatewayKeyInfo | None = request.scope.get("omniai_gateway_key")

    if gateway_key is not None:
        rpm_ok, retry_after = container.gateway_keys.check_and_consume_rpm(gateway_key)
        if not rpm_ok:
            return openai_error_response(
                429,
                message=f"Rate limit exceeded for key {gateway_key.key_prefix} ({gateway_key.rpm_limit} RPM).",
                error_type="rate_limit_error",
                code="rate_limit_exceeded",
                headers={"Retry-After": str(retry_after)},
            )

    try:
        cost_pref, explicit_prov, explicit_model, is_code_mode = await _resolve_requested_model(
            container,
            req.model,
            gateway_key,
        )
    except LookupError as exc:
        return openai_error_response(
            404,
            message=str(exc),
            error_type="invalid_request_error",
            code="model_not_found",
        )

    allow_web = gateway_key.allow_web_bridge if gateway_key is not None else True
    if explicit_prov is not None and not allow_web:
        providers = await container.registry.list_providers()
        target_prov = next((p for p in providers if p.id == explicit_prov), None)
        if target_prov is not None and target_prov.contour == Contour.WEB_HANDOFF:
            return openai_error_response(
                403,
                message=f"Model {req.model!r} uses Web-Bridge contour, which is disabled on this API key.",
                error_type="permission_error",
                code="web_bridge_disabled",
            )

    text_messages, raw_messages, triage_prompt, has_vision = _normalize_openai_messages(
        req.messages
    )
    if is_code_mode:
        triage_prompt = f"[Code task] {triage_prompt}"

    prompt_req = ChatPromptRequest(
        prompt=triage_prompt[:32000],
        cost_preference=cost_pref,
        explicit_provider_id=explicit_prov,
        explicit_model_id=explicit_model,
        requires_tools=bool(req.tools),
        requires_vision=has_vision,
    )

    try:
        assessment, candidate_routes, _rejections = await container.router.select_candidate_routes(
            prompt_req,
            max_candidates=10,
        )
    except RouteExhaustedError as exc:
        return openai_error_response(
            503,
            message=container.redactor.redact(str(exc)),
            error_type="server_error",
            code="routes_exhausted",
        )

    if not allow_web:
        candidate_routes = [
            r for r in candidate_routes if r.provider.contour != Contour.WEB_HANDOFF
        ]
        if not candidate_routes:
            return openai_error_response(
                503,
                message="No eligible API/Local models have available quota (Web-Bridge is disabled for this key).",
                error_type="server_error",
                code="routes_exhausted",
            )

    eff_max_tokens = req.max_completion_tokens if req.max_completion_tokens is not None else req.max_tokens
    completion_id = f"chatcmpl-{uuid4().hex[:24]}"
    created_unix = int(time.time())
    include_stream_usage = bool(
        isinstance(req.stream_options, dict) and req.stream_options.get("include_usage")
    )

    # Prime the stream up to the first chunk so Multi-Key rotation, Self-Healing Proxy,
    # and Waterfall failover complete BEFORE HTTP status and X-OmniAI-* headers are committed.
    active_idx = 0
    failed_providers: set[str] = set()
    active_route: SelectedRoute = candidate_routes[0]
    active_stream_iter: AsyncIterator[StreamChunk] | None = None
    primed_first_chunk: StreamChunk | None = None
    active_adapter: Any = None
    dlp_redacted_total = 0
    last_error_code = "PROVIDER_ERROR"
    last_error_msg = "All candidate routes failed."
    last_http_status = 502

    while active_idx < len(candidate_routes):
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
            if current_route.provider.contour != Contour.WEB_HANDOFF:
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

            route_dlp, _ = should_apply_dlp(
                current_route.provider,
                current_route.model,
                dlp_enabled=container.settings.dlp_enabled,
                dlp_allow_paid_zero_retention=container.settings.dlp_allow_paid_zero_retention,
            )
            if route_dlp:
                dispatch_text, dispatch_raw, dlp_redacted_total = _scrub_messages_with_dlp(
                    text_messages,
                    raw_messages,
                )
            else:
                dispatch_text = [dict(m) for m in text_messages]
                dispatch_raw = [dict(m) for m in raw_messages]
                dlp_redacted_total = 0

            if isinstance(adapter, DirectApiAdapter):
                raw_iter = adapter.stream_chat(
                    provider=current_route.provider,
                    model_slug=current_route.model.model_slug,
                    messages=dispatch_text,
                    raw_openai_messages=dispatch_raw,
                    temperature=req.temperature,
                    max_tokens=eff_max_tokens,
                    tools=req.tools,
                    tool_choice=req.tool_choice,
                    response_format=req.response_format,
                )
            elif isinstance(adapter, WebBridgeProviderAdapter):
                raw_iter = adapter.stream_chat(
                    provider=current_route.provider,
                    model_slug=current_route.model.model_slug,
                    messages=dispatch_text,
                    conversation_id=f"openai_gw_{completion_id}",
                    message_id=completion_id,
                )
            else:
                raw_iter = adapter.stream_chat(
                    provider=current_route.provider,
                    model_slug=current_route.model.model_slug,
                    messages=dispatch_text,
                )

            aiter = raw_iter.__aiter__()
            try:
                first_item = await aiter.__anext__()
            except StopAsyncIteration:
                first_item = StreamChunk(delta_text="", finish_reason="stop")
            except ProviderCallError:
                raise
            except Exception as raw_exc:
                is_rec, diag_code, diag_msg = classify_proxy_network_error(
                    raw_exc,
                    using_proxy=current_route.provider.proxy_policy != ProxyPolicy.DIRECT,
                )
                if is_rec:
                    raise ProviderCallError(
                        diag_msg,
                        error_code=diag_code,
                        is_network_error=True,
                    ) from raw_exc
                raise

            primed_first_chunk = first_item
            active_stream_iter = aiter
            active_adapter = adapter
            break
        except ProviderCallError as exc:
            safe_msg = container.redactor.redact(exc.message)
            last_error_code = exc.error_code
            last_error_msg = safe_msg
            last_http_status = 429 if exc.status_code == 429 or exc.error_code in {"RATE_LIMIT", "QUOTA_EXHAUSTED"} else 502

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

            next_pick = await _pick_next_gateway_fallback(
                container,
                candidate_routes[active_idx + 1 :],
                failed_providers=failed_providers,
            )
            if next_pick is not None:
                offset, fallback_route = next_pick
                await container.audit.log_event(
                    event_type="ROUTE_FALLBACK",
                    actor="openai_gateway",
                    severity=AuditSeverity.WARN,
                    target_type="gateway_completion",
                    target_id=completion_id,
                    payload={
                        "from_provider": current_route.provider.id,
                        "from_model": current_route.model.id,
                        "to_provider": fallback_route.provider.id,
                        "to_model": fallback_route.model.id,
                        "error_code": exc.error_code,
                        "reason": safe_msg,
                    },
                )
                active_idx = active_idx + 1 + offset
                continue

            return openai_error_response(
                last_http_status,
                message=last_error_msg,
                error_type="rate_limit_error" if last_http_status == 429 else "api_error",
                code=last_error_code.lower(),
            )

    if primed_first_chunk is None or active_stream_iter is None:
        return openai_error_response(
            last_http_status,
            message=last_error_msg,
            error_type="api_error",
            code=last_error_code.lower(),
        )

    # Resolve initial diagnostic headers
    transport_header = active_route.transport_used
    if isinstance(active_adapter, WebBridgeProviderAdapter):
        wb_peek = active_adapter.last_execution_meta.get(completion_id)
        if isinstance(wb_peek, dict) and wb_peek.get("transport_used") in {
            "web_extension",
            "web_playwright",
        }:
            transport_header = str(wb_peek["transport_used"])  # type: ignore[assignment]

    key_slot_header = primed_first_chunk.key_slot_used or "key_1"
    if active_route.provider.contour in {Contour.LOCAL_RUNTIME, Contour.WEB_HANDOFF}:
        key_slot_header = primed_first_chunk.key_slot_used or "n/a"

    diag_headers = {
        "X-OmniAI-Provider": active_route.provider.id,
        "X-OmniAI-Model": active_route.model.id,
        "X-OmniAI-Transport": str(transport_header),
        "X-OmniAI-Key-Slot": key_slot_header,
    }

    async def _finalize_accounting(
        *,
        prompt_toks: int,
        completion_toks: int,
        reasoning_toks: int,
        ttft_val: float | None,
        final_key_slot: str | None,
        final_transport: str,
    ) -> None:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        await container.circuit_breaker.record_success(active_route.provider.id)
        with contextlib.suppress(Exception):
            await container.catalog_sync.record_model_telemetry(
                active_route.model.id,
                ttft_ms=ttft_val,
                success=True,
            )
        conv_label = (
            f"OpenAI API ({gateway_key.name})"
            if gateway_key is not None
            else "OpenAI API (Local Admin)"
        )
        usage_res = await container.quota_ledger.record_usage(
            provider_id=active_route.provider.id,
            model=active_route.model,
            receipt_id=None,
            category_id=assessment.triage.category_id,
            prompt_tokens=prompt_toks,
            completion_tokens=completion_toks,
            reasoning_tokens=reasoning_toks,
            latency_ms=latency_ms,
            escalated=False,
            conversation_title=conv_label,
            key_slot=final_key_slot,
        )
        total_toks = usage_res.prompt_tokens + usage_res.completion_tokens + reasoning_toks
        if gateway_key is not None:
            await container.gateway_keys.record_key_usage(gateway_key.id, total_toks)
        await container.audit.log_event(
            event_type="OPENAI_GATEWAY_COMPLETION",
            actor=f"gateway_key:{gateway_key.id}" if gateway_key is not None else "admin",
            severity=AuditSeverity.INFO,
            target_type="model",
            target_id=active_route.model.id,
            payload={
                "completion_id": completion_id,
                "requested_model": req.model,
                "resolved_model": active_route.model.id,
                "provider_id": active_route.provider.id,
                "transport": final_transport,
                "key_slot": final_key_slot or key_slot_header,
                "stream": req.stream,
                "prompt_tokens": usage_res.prompt_tokens,
                "completion_tokens": usage_res.completion_tokens,
                "dlp_redacted_count": dlp_redacted_total,
                "latency_ms": latency_ms,
            },
        )

    resolved_model_name = active_route.model.id

    if req.stream:
        async def _sse_generator() -> AsyncIterator[str]:
            prompt_tokens = 0
            completion_tokens = 0
            reasoning_tokens = 0
            ttft_ms: float | None = None
            used_slot: str | None = primed_first_chunk.key_slot_used
            finish_reason = "stop"
            sent_role = False

            async def _iter_all() -> AsyncIterator[StreamChunk]:
                assert primed_first_chunk is not None
                assert active_stream_iter is not None
                yield primed_first_chunk
                async for nxt in active_stream_iter:
                    yield nxt

            try:
                async for chunk in _iter_all():
                    if chunk.ttft_ms is not None:
                        ttft_ms = chunk.ttft_ms
                    if chunk.key_slot_used is not None:
                        used_slot = chunk.key_slot_used
                    if chunk.prompt_tokens is not None:
                        prompt_tokens = chunk.prompt_tokens
                    if chunk.completion_tokens is not None:
                        completion_tokens = chunk.completion_tokens
                    if chunk.reasoning_tokens is not None:
                        reasoning_tokens = chunk.reasoning_tokens
                    if chunk.finish_reason:
                        finish_reason = chunk.finish_reason

                    if not sent_role:
                        sent_role = True
                        role_chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_unix,
                            "model": resolved_model_name,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant"},
                                    "finish_reason": None,
                                }
                            ],
                        }
                        yield f"data: {json.dumps(role_chunk, ensure_ascii=False)}\n\n"

                    if chunk.delta_text:
                        delta_field = (
                            {"reasoning_content": chunk.delta_text}
                            if chunk.is_reasoning
                            else {"content": chunk.delta_text}
                        )
                        sse_obj = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_unix,
                            "model": resolved_model_name,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": delta_field,
                                    "finish_reason": None,
                                }
                            ],
                        }
                        yield f"data: {json.dumps(sse_obj, ensure_ascii=False)}\n\n"

                    if chunk.tool_calls_delta:
                        tc_obj = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created_unix,
                            "model": resolved_model_name,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"tool_calls": chunk.tool_calls_delta},
                                    "finish_reason": None,
                                }
                            ],
                        }
                        yield f"data: {json.dumps(tc_obj, ensure_ascii=False)}\n\n"

                stop_obj = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created_unix,
                    "model": resolved_model_name,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {},
                            "finish_reason": finish_reason,
                        }
                    ],
                }
                yield f"data: {json.dumps(stop_obj, ensure_ascii=False)}\n\n"

                eff_prompt = prompt_tokens or max(4, len(triage_prompt) // 4)
                eff_comp = completion_tokens or 1
                if include_stream_usage:
                    usage_chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created_unix,
                        "model": resolved_model_name,
                        "choices": [],
                        "usage": {
                            "prompt_tokens": eff_prompt,
                            "completion_tokens": eff_comp,
                            "total_tokens": eff_prompt + eff_comp + reasoning_tokens,
                        },
                    }
                    yield f"data: {json.dumps(usage_chunk, ensure_ascii=False)}\n\n"

                actual_tr = str(transport_header)
                if isinstance(active_adapter, WebBridgeProviderAdapter):
                    wb_meta = active_adapter.last_execution_meta.pop(completion_id, None)
                    if isinstance(wb_meta, dict) and wb_meta.get("transport_used"):
                        actual_tr = str(wb_meta["transport_used"])

                await _finalize_accounting(
                    prompt_toks=eff_prompt,
                    completion_toks=eff_comp,
                    reasoning_toks=reasoning_tokens,
                    ttft_val=ttft_ms,
                    final_key_slot=used_slot,
                    final_transport=actual_tr,
                )
                yield "data: [DONE]\n\n"
            except Exception as stream_exc:
                safe_err = container.redactor.redact(str(stream_exc))
                err_chunk = {
                    "error": {
                        "message": safe_err,
                        "type": "api_error",
                        "code": "stream_interrupted",
                    }
                }
                yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"

        sse_headers = {
            **diag_headers,
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
        return StreamingResponse(
            _sse_generator(),
            media_type="text/event-stream",
            headers=sse_headers,
        )

    # Non-streaming (stream=False): collect full completion
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_call_batches: list[list[dict[str, Any]]] = []
    prompt_tokens = 0
    completion_tokens = 0
    reasoning_tokens = 0
    ttft_ms: float | None = None
    used_slot: str | None = primed_first_chunk.key_slot_used
    finish_reason = "stop"

    def _consume_chunk(c: StreamChunk) -> None:
        nonlocal prompt_tokens, completion_tokens, reasoning_tokens, ttft_ms, used_slot, finish_reason
        if c.delta_text:
            if c.is_reasoning:
                reasoning_parts.append(c.delta_text)
            else:
                content_parts.append(c.delta_text)
        if c.tool_calls_delta:
            tool_call_batches.append(c.tool_calls_delta)
        if c.ttft_ms is not None:
            ttft_ms = c.ttft_ms
        if c.key_slot_used is not None:
            used_slot = c.key_slot_used
        if c.prompt_tokens is not None:
            prompt_tokens = c.prompt_tokens
        if c.completion_tokens is not None:
            completion_tokens = c.completion_tokens
        if c.reasoning_tokens is not None:
            reasoning_tokens = c.reasoning_tokens
        if c.finish_reason:
            finish_reason = c.finish_reason

    _consume_chunk(primed_first_chunk)
    try:
        async for chunk in active_stream_iter:
            _consume_chunk(chunk)
    except ProviderCallError as exc:
        safe_err = container.redactor.redact(exc.message)
        return openai_error_response(
            429 if exc.status_code == 429 else 502,
            message=safe_err,
            error_type="api_error",
            code=exc.error_code.lower(),
        )
    except Exception as raw_exc:
        _, diag_code, diag_msg = classify_proxy_network_error(
            raw_exc,
            using_proxy=active_route.provider.proxy_policy != ProxyPolicy.DIRECT,
        )
        return openai_error_response(
            502,
            message=container.redactor.redact(diag_msg),
            error_type="api_error",
            code=diag_code.lower(),
        )

    actual_transport = str(transport_header)
    if isinstance(active_adapter, WebBridgeProviderAdapter):
        wb_meta = active_adapter.last_execution_meta.pop(completion_id, None)
        if isinstance(wb_meta, dict) and wb_meta.get("transport_used"):
            actual_transport = str(wb_meta["transport_used"])

    diag_headers["X-OmniAI-Transport"] = actual_transport
    if used_slot:
        diag_headers["X-OmniAI-Key-Slot"] = used_slot

    full_content = "".join(content_parts)
    full_reasoning = "".join(reasoning_parts)
    assembled_tools = _assemble_tool_calls(tool_call_batches)

    eff_prompt = prompt_tokens or max(4, len(triage_prompt) // 4)
    eff_comp = completion_tokens or max(1, (len(full_content) + len(full_reasoning)) // 4)
    await _finalize_accounting(
        prompt_toks=eff_prompt,
        completion_toks=eff_comp,
        reasoning_toks=reasoning_tokens,
        ttft_val=ttft_ms,
        final_key_slot=used_slot,
        final_transport=actual_transport,
    )

    assistant_msg: dict[str, Any] = {
        "role": "assistant",
        "content": full_content if (full_content or not assembled_tools) else None,
    }
    if full_reasoning:
        assistant_msg["reasoning_content"] = full_reasoning
    if assembled_tools:
        assistant_msg["tool_calls"] = assembled_tools
        if finish_reason == "stop":
            finish_reason = "tool_calls"

    response_body: dict[str, Any] = {
        "id": completion_id,
        "object": "chat.completion",
        "created": created_unix,
        "model": resolved_model_name,
        "choices": [
            {
                "index": 0,
                "message": assistant_msg,
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": eff_prompt,
            "completion_tokens": eff_comp,
            "total_tokens": eff_prompt + eff_comp + reasoning_tokens,
        },
    }
    return JSONResponse(status_code=200, content=response_body, headers=diag_headers)
