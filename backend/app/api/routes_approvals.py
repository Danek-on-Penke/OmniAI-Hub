"""REST routes for HITL approvals queue (/api/v1/approvals/*)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.approvals import ApprovalStateError
from app.core.models import (
    ApprovalRequestItem,
    ApprovalResolveRequest,
    ApprovalStatus,
)

router = APIRouter(prefix="/api/v1/approvals", tags=["Approvals & Audit"])


@router.get("", response_model=list[ApprovalRequestItem])
async def list_approvals(
    container: ContainerDep,
    status_filter: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
) -> list[ApprovalRequestItem]:
    return await container.approval_service.list_approvals(status=status_filter)


@router.post("/{approval_id}/resolve", response_model=ApprovalRequestItem)
async def resolve_approval(
    approval_id: str,
    body: ApprovalResolveRequest,
    container: ContainerDep,
) -> ApprovalRequestItem:
    try:
        item = await container.approval_service.resolve_approval(
            approval_id=approval_id,
            decision=body.decision,
            decision_note=body.decision_note,
        )
    except ApprovalStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "APPROVAL_ALREADY_RESOLVED", "message": str(exc)},
        ) from exc

    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "APPROVAL_NOT_FOUND", "message": f"Approval {approval_id!r} not found"},
        )
    return item
