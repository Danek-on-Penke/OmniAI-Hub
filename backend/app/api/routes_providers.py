"""Providers, keyring secrets, Circuit Breaker reset, quota calibration, and proxy geo checks."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.api.deps import ContainerDep
from app.core.models import (
    CatalogListResponse,
    CatalogModelToggleRequest,
    CatalogSyncRequest,
    CatalogSyncResponse,
    CustomProviderIngestRequest,
    CustomProviderIngestResponse,
    DiscoveredModelItem,
    DiscoveredModelTier,
    PingResult,
    ProviderKeysStatusResponse,
    ProviderKeysUpdateRequest,
    ProviderLimitProfile,
    ProviderLimitProfileUpdate,
    ProviderStatus,
    ProxyProfileStatus,
    QuotaBucketStatus,
)
from app.network.geo_drift import GeoCheckResult
from app.network.proxy_router import ProxyConfigError

router = APIRouter(prefix="/api/v1", tags=["Providers & Proxies"])


class ProviderPatchBody(BaseModel):
    enabled: bool


class SecretUpdateBody(BaseModel):
    secret_value: str = Field(min_length=1)


class QuotaCalibrateBody(BaseModel):
    window_name: str = Field(min_length=1)
    used_units: float = Field(ge=0.0)
    reset_at: str | None = None


class CheckGeoBody(BaseModel):
    proxy_profile_id: str | None = None


@router.get("/providers", response_model=list[ProviderStatus])
async def list_providers(container: ContainerDep) -> list[ProviderStatus]:
    return await container.registry.list_providers()


@router.get("/providers/catalog", response_model=CatalogListResponse)
async def list_providers_catalog(
    container: ContainerDep,
    only_free: Annotated[bool, Query()] = False,
    provider_id: Annotated[str | None, Query()] = None,
    tier: Annotated[DiscoveredModelTier | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    min_context: Annotated[int | None, Query(ge=0)] = None,
    enabled_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CatalogListResponse:
    return await container.catalog_sync.list_catalog(
        only_free=only_free,
        provider_id=provider_id,
        tier=tier,
        search=search,
        min_context=min_context,
        enabled_only=enabled_only,
        limit=limit,
        offset=offset,
    )


@router.post("/providers/catalog/sync", response_model=CatalogSyncResponse)
async def sync_providers_catalog(
    container: ContainerDep,
    body: CatalogSyncRequest | None = None,
) -> CatalogSyncResponse:
    target_pid = body.provider_id if body else None
    return await container.catalog_sync.sync_catalog(provider_id=target_pid)


@router.patch("/providers/catalog/models", response_model=DiscoveredModelItem)
async def toggle_catalog_model(
    body: CatalogModelToggleRequest,
    container: ContainerDep,
) -> DiscoveredModelItem:
    updated = await container.catalog_sync.set_model_enabled(body.model_id, body.enabled)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Catalog model {body.model_id!r} not found")
    return updated


@router.post("/providers/custom/ingest", response_model=CustomProviderIngestResponse)
async def ingest_custom_openai_provider(
    body: CustomProviderIngestRequest,
    container: ContainerDep,
) -> CustomProviderIngestResponse:
    try:
        return await container.catalog_sync.ingest_custom_provider(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/providers/{provider_id}/keys", response_model=ProviderKeysStatusResponse)
async def put_provider_key_pool(
    provider_id: str,
    body: ProviderKeysUpdateRequest,
    container: ContainerDep,
) -> ProviderKeysStatusResponse:
    try:
        res = await container.registry.set_provider_keys(
            provider_id,
            body.api_keys,
            append=body.append,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if res is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return res


@router.delete("/providers/{provider_id}/keys/{key_slot}", response_model=ProviderKeysStatusResponse)
async def delete_provider_key_slot(
    provider_id: str,
    key_slot: str,
    container: ContainerDep,
) -> ProviderKeysStatusResponse:
    res = await container.registry.delete_provider_key_slot(provider_id, key_slot)
    if res is None:
        raise HTTPException(
            status_code=404,
            detail=f"Key slot {key_slot!r} or provider {provider_id!r} not found",
        )
    return res


@router.patch("/providers/{provider_id}", response_model=ProviderStatus)
async def patch_provider(
    provider_id: str,
    body: ProviderPatchBody,
    container: ContainerDep,
) -> ProviderStatus:
    updated = await container.registry.set_provider_enabled(provider_id, body.enabled)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return updated


@router.put("/providers/{provider_id}/secret", status_code=status.HTTP_204_NO_CONTENT)
async def put_provider_secret(
    provider_id: str,
    body: SecretUpdateBody,
    container: ContainerDep,
) -> Response:
    ok = await container.registry.set_provider_secret(provider_id, body.secret_value)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/providers/{provider_id}/secret", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider_secret(
    provider_id: str,
    container: ContainerDep,
) -> Response:
    ok = await container.registry.delete_provider_secret(provider_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/providers/{provider_id}/ping", response_model=PingResult)
async def ping_provider(
    provider_id: str,
    container: ContainerDep,
) -> PingResult:
    result = await container.registry.ping_provider(provider_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return result


@router.post("/providers/{provider_id}/circuit/reset", response_model=ProviderStatus)
async def reset_provider_circuit(
    provider_id: str,
    container: ContainerDep,
) -> ProviderStatus:
    provider = await container.registry.get_provider(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    await container.circuit_breaker.reset(provider_id, actor="user")
    updated = await container.registry.get_provider(provider_id)
    assert updated is not None
    return updated


@router.post("/providers/{provider_id}/quota/calibrate", response_model=QuotaBucketStatus)
async def calibrate_provider_quota(
    provider_id: str,
    body: QuotaCalibrateBody,
    container: ContainerDep,
) -> QuotaBucketStatus:
    provider = await container.registry.get_provider(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    try:
        return await container.quota_ledger.calibrate_quota(
            provider_id=provider_id,
            window_name=body.window_name,
            used_units=body.used_units,
            reset_at=body.reset_at,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/providers/{provider_id}/limits", response_model=ProviderLimitProfile)
async def update_provider_limits(
    provider_id: str,
    body: ProviderLimitProfileUpdate,
    container: ContainerDep,
) -> ProviderLimitProfile:
    updated = await container.quota_ledger.update_provider_limits(provider_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id!r} not found")
    return updated


@router.get("/proxies", response_model=list[ProxyProfileStatus])
async def list_proxies(container: ContainerDep) -> list[ProxyProfileStatus]:
    return await container.registry.list_proxy_profiles()


@router.post("/proxies/check-geo", response_model=list[GeoCheckResult])
async def check_proxies_geo(
    container: ContainerDep,
    body: CheckGeoBody | None = None,
) -> list[GeoCheckResult]:
    profile_id = body.proxy_profile_id if body else None
    try:
        return await container.geo_checker.check_all_profiles(
            proxy_profile_id=profile_id,
            force=True,
        )
    except ProxyConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
