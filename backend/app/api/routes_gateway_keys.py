"""Admin management endpoints for external OpenAI-compatible gateway API keys (sk-omni-*)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import ContainerDep
from app.core.models import (
    GatewayKeyCreatedResponse,
    GatewayKeyCreateRequest,
    GatewayKeyInfo,
    GatewayKeyListResponse,
)

router = APIRouter(prefix="/api/v1/gateway", tags=["OpenAI Gateway"])


@router.get("/keys", response_model=GatewayKeyListResponse)
async def list_gateway_keys(container: ContainerDep) -> GatewayKeyListResponse:
    items = await container.gateway_keys.list_keys()
    port = container.settings.port
    base_url = f"http://127.0.0.1:{port}/v1"
    profile = await container.device_auth.get_profile()
    tailscale_urls: list[str] = []
    if profile.remote_access_enabled or profile.allow_tunnel:
        for hint in profile.tailscale_hints:
            clean = hint.strip()
            if clean:
                if clean.startswith(("http://", "https://")):
                    tailscale_urls.append(f"{clean.rstrip('/')}/v1")
                else:
                    tailscale_urls.append(f"http://{clean}:{port}/v1")
    return GatewayKeyListResponse(
        items=items,
        base_url=base_url,
        tailscale_base_urls=tailscale_urls,
    )


@router.post("/keys", response_model=GatewayKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_gateway_key(
    req: GatewayKeyCreateRequest,
    container: ContainerDep,
) -> GatewayKeyCreatedResponse:
    return await container.gateway_keys.create_key(req)


@router.delete("/keys/{key_id}", response_model=GatewayKeyInfo)
async def revoke_gateway_key(
    key_id: str,
    container: ContainerDep,
) -> GatewayKeyInfo:
    try:
        return await container.gateway_keys.revoke_key(key_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "GATEWAY_KEY_NOT_FOUND",
                "message": str(exc),
            },
        ) from exc
