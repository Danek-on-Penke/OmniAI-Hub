"""REST routes for project registration, activation, AGENTS.md, and SafePathResolver file reads."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.models import (
    Project,
    ProjectAgentsMdResponse,
    ProjectCreateRequest,
    ProjectFileContentResponse,
    ProjectFileEntry,
    ProjectFileMutationResponse,
    ProjectFileWriteRequest,
    ProjectMkdirRequest,
)
from app.core.security import PathSecurityError
from app.projects.project_service import ProjectConflictError

router = APIRouter(prefix="/api/v1/projects", tags=["Projects"])


@router.get("", response_model=list[Project])
async def list_projects(container: ContainerDep) -> list[Project]:
    return await container.project_service.list_projects()


@router.post("", response_model=Project, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreateRequest,
    container: ContainerDep,
) -> Project:
    try:
        return await container.project_service.create_project(body)
    except ProjectConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "PROJECT_EXISTS", "message": str(exc)},
        ) from exc
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_PROJECT_PATH", "message": str(exc)},
        ) from exc


@router.post("/{project_id}/activate", response_model=Project)
async def activate_project(project_id: str, container: ContainerDep) -> Project:
    project = await container.project_service.activate_project(project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": f"Project {project_id!r} not found"},
        )
    return project


@router.get("/{project_id}/agents-md", response_model=ProjectAgentsMdResponse)
async def read_project_agents_md(
    project_id: str,
    container: ContainerDep,
) -> ProjectAgentsMdResponse:
    try:
        return await container.project_service.read_agents_md(project_id)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get("/{project_id}/files", response_model=list[ProjectFileEntry])
async def list_project_files(
    project_id: str,
    container: ContainerDep,
    q: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 50,
    include_dirs: Annotated[bool, Query()] = False,
) -> list[ProjectFileEntry]:
    try:
        return await container.project_service.list_files(
            project_id,
            query=q,
            limit=limit,
            include_dirs=include_dirs,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get("/{project_id}/file", response_model=ProjectFileContentResponse)
async def read_project_file(
    project_id: str,
    container: ContainerDep,
    path: Annotated[str, Query(min_length=1)],
) -> ProjectFileContentResponse:
    try:
        return await container.project_service.read_file(project_id, rel_path=path)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "FILE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "UNREADABLE_FILE", "message": str(exc)},
        ) from exc


@router.put("/{project_id}/file", response_model=ProjectFileMutationResponse)
async def write_project_file(
    project_id: str,
    body: ProjectFileWriteRequest,
    container: ContainerDep,
) -> ProjectFileMutationResponse:
    try:
        return await container.project_service.write_file(
            project_id,
            rel_path=body.path,
            content=body.content,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_FILE_WRITE", "message": str(exc)},
        ) from exc


@router.post("/{project_id}/mkdir", response_model=ProjectFileMutationResponse)
async def create_project_directory(
    project_id: str,
    body: ProjectMkdirRequest,
    container: ContainerDep,
) -> ProjectFileMutationResponse:
    try:
        return await container.project_service.mkdir(project_id, rel_path=body.path)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PROJECT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ProjectConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "PATH_CONFLICT", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_DIR_PATH", "message": str(exc)},
        ) from exc


@router.delete("/{project_id}/file", response_model=ProjectFileMutationResponse)
async def delete_project_file(
    project_id: str,
    container: ContainerDep,
    path: Annotated[str, Query(min_length=1)],
) -> ProjectFileMutationResponse:
    try:
        return await container.project_service.delete_file(project_id, rel_path=path)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "FILE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_FILE_DELETE", "message": str(exc)},
        ) from exc
