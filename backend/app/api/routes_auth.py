"""Personal profile & remote device pairing/revocation routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.deps import ContainerDep
from app.core.device_auth import DeviceAuthError, is_loopback_client
from app.core.models import (
    DeviceClaimRequest,
    DeviceClaimResponse,
    DevicePairCodeResponse,
    PairedDeviceInfo,
    UserProfileResponse,
    UserProfileUpdateRequest,
)

router = APIRouter(prefix="/api/v1", tags=["Auth & Profile"])


@router.get("/profile", response_model=UserProfileResponse)
async def get_user_profile(container: ContainerDep) -> UserProfileResponse:
    return await container.device_auth.get_profile()


@router.put("/profile", response_model=UserProfileResponse)
async def update_user_profile(
    body: UserProfileUpdateRequest,
    container: ContainerDep,
) -> UserProfileResponse:
    return await container.device_auth.update_profile(body)


@router.post("/auth/devices/pair-code", response_model=DevicePairCodeResponse)
async def issue_device_pair_code(
    request: Request,
    container: ContainerDep,
) -> DevicePairCodeResponse:
    client_ip = request.client.host if request.client else None
    try:
        return await container.device_auth.issue_pair_code(client_ip)
    except DeviceAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code, "message": exc.message},
        ) from exc


@router.post("/auth/devices/claim", response_model=DeviceClaimResponse)
async def claim_device_pair_code(
    body: DeviceClaimRequest,
    request: Request,
    container: ContainerDep,
) -> DeviceClaimResponse:
    client_ip = request.client.host if request.client else None
    # If caller arrives over tunnel from remote LAN/Tailscale, enforce remote access enabled & private/Tailscale IP already verified by middleware.
    if not is_loopback_client(client_ip):
        remote_ok = await container.device_auth.is_remote_access_allowed()
        if not remote_ok:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "TUNNEL_DISABLED",
                    "message": "Удалённый доступ по туннелю отключён на целевом ПК.",
                },
            )
    try:
        return await container.device_auth.claim_pair_code(
            pairing_code=body.pairing_code,
            device_name=body.device_name,
            client_ip=client_ip,
        )
    except DeviceAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code, "message": exc.message},
        ) from exc


@router.get("/auth/devices", response_model=list[PairedDeviceInfo])
async def list_paired_devices(container: ContainerDep) -> list[PairedDeviceInfo]:
    return await container.device_auth.list_devices()


@router.delete("/auth/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_paired_device(
    device_id: str,
    container: ContainerDep,
) -> Response:
    ok = await container.device_auth.revoke_device(device_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Paired device {device_id!r} not found or already revoked")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
