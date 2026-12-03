"""Providers, keyring secrets, Circuit Breaker reset, quota calibration, and proxy geo checks."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.deps import ContainerDep
from app.core.models import (
    PingResult,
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
