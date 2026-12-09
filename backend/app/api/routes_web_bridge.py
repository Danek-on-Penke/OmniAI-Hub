"""REST API endpoints for Stage 6B Hybrid Web-Chat Bridge (Site Adapters, Transports & ChannelArbiter)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import ContainerDep
from app.core.models import (
    WebAdapterOpenTabResponse,
    WebAdapterPatchRequest,
    WebAdapterStatus,
    WebAdapterTestResponse,
    WebAdapterUpsertRequest,
    WebBridgePlaywrightTransportStatus,
    WebBridgeSettingsUpdateRequest,
    WebBridgeStatusResponse,
)
from app.web_bridge.adapter_loader import (
    WebAdapterBuiltinConflictError,
    WebAdapterNotFoundError,
    WebAdapterValidationError,
)

router = APIRouter(prefix="/api/v1/web-bridge", tags=["Browser Handoff"])


@router.get("/status", response_model=WebBridgeStatusResponse)
async def get_web_bridge_status(container: ContainerDep) -> WebBridgeStatusResponse:
    return await container.channel_arbiter.get_status_summary()


@router.patch("/settings", response_model=WebBridgeStatusResponse)
async def update_web_bridge_settings(
    body: WebBridgeSettingsUpdateRequest,
    container: ContainerDep,
) -> WebBridgeStatusResponse:
    await container.channel_arbiter.update_settings(body)
    return await container.channel_arbiter.get_status_summary()


@router.post("/playwright/check", response_model=WebBridgePlaywrightTransportStatus)
async def check_playwright_readiness(
    container: ContainerDep,
) -> WebBridgePlaywrightTransportStatus:
    settings = await container.channel_arbiter.get_settings()
    return await container.channel_arbiter.playwright_worker.get_status(
        settings,
        verify_filesystem=True,
    )


@router.get("/adapters", response_model=list[WebAdapterStatus])
async def list_web_adapters(container: ContainerDep) -> list[WebAdapterStatus]:
    transports = await container.channel_arbiter.get_available_transports()
    items = await container.web_adapter_loader.list_adapters(available_transports=transports)
    enriched: list[WebAdapterStatus] = []
    for item in items:
        plan = await container.channel_arbiter.choose_web_transport_by_id(
            item.id,
            explicit_web=True,
        )
        enriched.append(item.model_copy(update={"preferred_transport": plan.primary}))
    return enriched


@router.post(
    "/adapters",
    response_model=WebAdapterStatus,
    status_code=status.HTTP_201_CREATED,
)
async def upsert_custom_web_adapter(
    body: WebAdapterUpsertRequest,
    container: ContainerDep,
) -> WebAdapterStatus:
    transports = await container.channel_arbiter.get_available_transports()
    try:
        created = await container.web_adapter_loader.upsert_custom_adapter(
            raw_recipe=body.raw_recipe,
            recipe_dict=body.recipe,
            available_transports=transports,
        )
    except WebAdapterValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "INVALID_WEB_ADAPTER_RECIPE",
                "message": str(exc),
            },
        ) from exc

    plan = await container.channel_arbiter.choose_web_transport_by_id(
        created.id,
        explicit_web=True,
    )
    return created.model_copy(update={"preferred_transport": plan.primary})


@router.patch("/adapters/{adapter_id}", response_model=WebAdapterStatus)
async def patch_web_adapter(
    adapter_id: str,
    body: WebAdapterPatchRequest,
    container: ContainerDep,
) -> WebAdapterStatus:
    transports = await container.channel_arbiter.get_available_transports()
    try:
        updated = await container.web_adapter_loader.patch_adapter(
            adapter_id,
            enabled=body.enabled,
            reset_cooldown=body.reset_cooldown,
            available_transports=transports,
        )
    except WebAdapterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "WEB_ADAPTER_NOT_FOUND", "message": str(exc)},
        ) from exc

    plan = await container.channel_arbiter.choose_web_transport_by_id(
        updated.id,
        explicit_web=True,
    )
    return updated.model_copy(update={"preferred_transport": plan.primary})


@router.delete(
    "/adapters/{adapter_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_custom_web_adapter(
    adapter_id: str,
    container: ContainerDep,
) -> Response:
    try:
        await container.web_adapter_loader.delete_custom_adapter(adapter_id)
    except WebAdapterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "WEB_ADAPTER_NOT_FOUND", "message": str(exc)},
        ) from exc
    except WebAdapterBuiltinConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "BUILTIN_WEB_ADAPTER", "message": str(exc)},
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/adapters/{adapter_id}/test", response_model=WebAdapterTestResponse)
async def test_web_adapter(
    adapter_id: str,
    container: ContainerDep,
) -> WebAdapterTestResponse:
    transports = await container.channel_arbiter.get_available_transports()
    try:
        status_item = await container.web_adapter_loader.get_adapter(
            adapter_id,
            available_transports=transports,
        )
        recipe = await container.web_adapter_loader.get_recipe(adapter_id)
    except WebAdapterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "WEB_ADAPTER_NOT_FOUND", "message": str(exc)},
        ) from exc

    plan = await container.channel_arbiter.choose_web_transport(recipe, explicit_web=True)
    ok = plan.primary is not None and not status_item.in_cooldown and status_item.enabled
    detail = (
        f"Рецепт {status_item.display_name} валиден (моделей: {len(status_item.models)}, "
        f"антибот: {status_item.antibot_strictness}, остаток лимита: "
        f"{status_item.remaining_requests_this_hour}/{status_item.human_behavior.max_requests_per_hour} запр./ч)."
    )
    return WebAdapterTestResponse(
        adapter_id=adapter_id,
        ok=ok,
        chosen_transport=plan.primary,
        fallback_transport=plan.fallback,
        in_cooldown=status_item.in_cooldown,
        remaining_requests_this_hour=status_item.remaining_requests_this_hour,
        arbiter_reason=plan.reason,
        detail=detail,
    )


@router.post("/adapters/{adapter_id}/open-tab", response_model=WebAdapterOpenTabResponse)
async def open_web_adapter_tab(
    adapter_id: str,
    container: ContainerDep,
) -> WebAdapterOpenTabResponse:
    try:
        target_url, dispatched, cleared = (
            await container.channel_arbiter.open_adapter_tab_and_clear_cooldown(adapter_id)
        )
    except WebAdapterNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "WEB_ADAPTER_NOT_FOUND", "message": str(exc)},
        ) from exc

    detail = (
        "Вкладка открыта/активирована в подключённом браузерном расширении; cooldown сброшен."
        if dispatched
        else "Cooldown сброшен; откройте вкладку в браузере для завершения входа/проверки."
    )
    return WebAdapterOpenTabResponse(
        adapter_id=adapter_id,
        target_url=target_url,
        dispatched_to_extension=dispatched,
        cooldown_cleared=cleared,
        detail=detail,
    )
