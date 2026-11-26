"""REST endpoints for the Multi-Agent Code Orchestrator (/api/v1/orchestrator/*)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.models import (
    OrchestratorApproveRequest,
    OrchestratorMergeRequest,
    OrchestratorPlanUpdateRequest,
    OrchestratorRollbackRequest,
    OrchestratorRun,
    OrchestratorRunCreateRequest,
    OrchestratorTaskLogsResponse,
)
from app.orchestrator.dag_planner import DagValidationError
from app.orchestrator.engine import (
    OrchestratorConflictError,
    OrchestratorError,
    OrchestratorNotFoundError,
)
from app.orchestrator.worktree_manager import (
    BoundaryViolationError,
    DirtyRepositoryError,
    WorktreeError,
)

router = APIRouter(prefix="/api/v1/orchestrator", tags=["Code Orchestrator"])


@router.get("/runs", response_model=list[OrchestratorRun])
async def list_orchestrator_runs(
    container: ContainerDep,
    project_id: Annotated[str | None, Query()] = None,
) -> list[OrchestratorRun]:
    return await container.orchestrator_engine.list_runs(project_id=project_id)


@router.post("/runs", response_model=OrchestratorRun, status_code=status.HTTP_201_CREATED)
async def create_orchestrator_run(
    body: OrchestratorRunCreateRequest,
    container: ContainerDep,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.create_run(body)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except DirtyRepositoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "DIRTY_REPOSITORY", "message": str(exc)},
        ) from exc
    except DagValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error_code": "DAG_VALIDATION_FAILED",
                "message": str(exc),
                "details": {"errors": exc.errors},
            },
        ) from exc
    except (WorktreeError, OrchestratorError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "ORCHESTRATOR_CREATE_FAILED", "message": str(exc)},
        ) from exc


@router.get("/runs/{run_id}", response_model=OrchestratorRun)
async def get_orchestrator_run(
    run_id: str,
    container: ContainerDep,
) -> OrchestratorRun:
    run = await container.orchestrator_engine.get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": f"Run {run_id!r} not found"},
        )
    return run


@router.put("/runs/{run_id}/plan", response_model=OrchestratorRun)
async def update_orchestrator_plan(
    run_id: str,
    body: OrchestratorPlanUpdateRequest,
    container: ContainerDep,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.update_plan(run_id, body)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except OrchestratorConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "INVALID_RUN_STATE", "message": str(exc)},
        ) from exc
    except DagValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error_code": "DAG_VALIDATION_FAILED",
                "message": str(exc),
                "details": {"errors": exc.errors},
            },
        ) from exc


@router.post("/runs/{run_id}/approve", response_model=OrchestratorRun, status_code=status.HTTP_202_ACCEPTED)
async def approve_orchestrator_run(
    run_id: str,
    container: ContainerDep,
    body: Annotated[OrchestratorApproveRequest | None, Body()] = None,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.approve_and_start(run_id, body)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except OrchestratorConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "INVALID_RUN_STATE", "message": str(exc)},
        ) from exc


@router.get("/runs/{run_id}/tasks/{task_id}/logs", response_model=OrchestratorTaskLogsResponse)
async def get_orchestrator_task_logs(
    run_id: str,
    task_id: str,
    container: ContainerDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> OrchestratorTaskLogsResponse:
    try:
        total, items = await container.orchestrator_engine.get_task_logs(
            run_id=run_id,
            task_id=task_id,
            offset=offset,
            limit=limit,
        )
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "TASK_NOT_FOUND", "message": str(exc)},
        ) from exc
    return OrchestratorTaskLogsResponse(
        run_id=run_id,
        dag_task_id=task_id,
        total_lines=total,
        offset=offset,
        items=items,
    )


@router.post("/runs/{run_id}/merge", response_model=OrchestratorRun)
async def merge_orchestrator_run(
    run_id: str,
    container: ContainerDep,
    body: Annotated[OrchestratorMergeRequest | None, Body()] = None,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.merge_run(run_id, body)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except (OrchestratorConflictError, BoundaryViolationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "MERGE_GATE_BLOCKED", "message": str(exc)},
        ) from exc


@router.post("/runs/{run_id}/rollback", response_model=OrchestratorRun)
async def rollback_orchestrator_run(
    run_id: str,
    container: ContainerDep,
    body: Annotated[OrchestratorRollbackRequest | None, Body()] = None,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.rollback_or_abort_run(run_id, body)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post("/runs/{run_id}/cleanup", response_model=OrchestratorRun)
async def cleanup_orchestrator_run(
    run_id: str,
    container: ContainerDep,
) -> OrchestratorRun:
    try:
        return await container.orchestrator_engine.cleanup_run(run_id)
    except OrchestratorNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except OrchestratorConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "INVALID_RUN_STATE", "message": str(exc)},
        ) from exc
