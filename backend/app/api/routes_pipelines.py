"""REST endpoints for Multimodal Pipelines (/api/v1/pipelines/*) and Artifact Store (/api/v1/artifacts/*)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.api.deps import ContainerDep
from app.core.models import (
    ArtifactItem,
    ArtifactPinRequest,
    ArtifactSaveToObsidianRequest,
    ArtifactSaveToObsidianResponse,
    ArtifactType,
    PipelineManifest,
    PipelineRunCreateRequest,
    PipelineRunItem,
    PipelineRunStatus,
)
from app.core.security import PathSecurityError
from app.pipelines.registry import PipelineInputError, PipelineNotFoundError
from app.pipelines.runner import PipelineRunNotFoundError

router = APIRouter(prefix="/api/v1", tags=["Pipelines & Artifacts"])


@router.get("/pipelines", response_model=list[PipelineManifest])
async def list_pipelines(container: ContainerDep) -> list[PipelineManifest]:
    return container.pipeline_registry.list_manifests()


@router.get("/pipelines/runs", response_model=list[PipelineRunItem])
async def list_pipeline_runs(
    container: ContainerDep,
    pipeline_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    status_filter: Annotated[PipelineRunStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PipelineRunItem]:
    return await container.pipeline_runner.list_runs(
        pipeline_id=pipeline_id,
        project_id=project_id,
        status=status_filter,
        limit=limit,
    )


@router.post(
    "/pipelines/{pipeline_id}/run",
    response_model=PipelineRunItem,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_pipeline_run(
    pipeline_id: str,
    body: PipelineRunCreateRequest,
    container: ContainerDep,
) -> PipelineRunItem:
    try:
        return await container.pipeline_runner.create_and_start_run(pipeline_id, body)
    except PipelineNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PIPELINE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except PipelineInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_PIPELINE_INPUT", "message": str(exc)},
        ) from exc


@router.get("/pipelines/runs/{pipeline_run_id}", response_model=PipelineRunItem)
async def get_pipeline_run(
    pipeline_run_id: str,
    container: ContainerDep,
) -> PipelineRunItem:
    run = await container.pipeline_runner.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "PIPELINE_RUN_NOT_FOUND",
                "message": f"Pipeline run {pipeline_run_id!r} not found",
            },
        )
    return run


@router.post("/pipelines/runs/{pipeline_run_id}/cancel", response_model=PipelineRunItem)
async def cancel_pipeline_run(
    pipeline_run_id: str,
    container: ContainerDep,
) -> PipelineRunItem:
    try:
        return await container.pipeline_runner.cancel_run(pipeline_run_id)
    except PipelineRunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PIPELINE_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get("/artifacts", response_model=list[ArtifactItem])
async def list_artifacts(
    container: ContainerDep,
    pipeline_run_id: Annotated[str | None, Query()] = None,
    artifact_type: Annotated[ArtifactType | None, Query()] = None,
    pinned: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ArtifactItem]:
    return await container.artifact_store.list_artifacts(
        pipeline_run_id=pipeline_run_id,
        artifact_type=artifact_type,
        pinned=pinned,
        limit=limit,
    )


@router.patch("/artifacts/{artifact_id}", response_model=ArtifactItem)
async def pin_artifact(
    artifact_id: str,
    body: ArtifactPinRequest,
    container: ContainerDep,
) -> ArtifactItem:
    updated = await container.artifact_store.set_pinned(artifact_id, body.pinned)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "ARTIFACT_NOT_FOUND", "message": f"Artifact {artifact_id!r} not found"},
        )
    return updated


@router.get("/artifacts/{artifact_id}/download")
async def download_artifact(
    artifact_id: str,
    container: ContainerDep,
    inline: Annotated[bool, Query()] = False,
) -> FileResponse:
    try:
        item, safe_path = await container.artifact_store.resolve_artifact_path(artifact_id)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "ARTIFACT_NOT_FOUND", "message": str(exc)},
        ) from exc

    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=safe_path,
        media_type=item.mime_type,
        filename=item.filename or safe_path.name,
        content_disposition_type=disposition,
    )


@router.post(
    "/artifacts/{artifact_id}/save-to-obsidian",
    response_model=ArtifactSaveToObsidianResponse,
)
async def save_artifact_to_obsidian(
    artifact_id: str,
    container: ContainerDep,
    body: ArtifactSaveToObsidianRequest | None = None,
) -> ArtifactSaveToObsidianResponse:
    try:
        return await container.artifact_store.save_to_obsidian(artifact_id, body)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "ARTIFACT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "OBSIDIAN_EXPORT_FAILED", "message": str(exc)},
        ) from exc
