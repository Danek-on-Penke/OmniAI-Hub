"""REST routes for Obsidian Vault configuration, indexing, hybrid RRF search, and note reading."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.models import (
    AuditSeverity,
    ObsidianConfigRequest,
    ObsidianGraphResponse,
    ObsidianNoteDetail,
    ObsidianNoteSaveRequest,
    ObsidianNoteSaveResponse,
    ObsidianNoteSummary,
    ObsidianReindexRequest,
    ObsidianReindexResponse,
    ObsidianSearchRequest,
    ObsidianSearchResponse,
    ObsidianStatus,
)
from app.core.security import PathSecurityError

router = APIRouter(prefix="/api/v1/memory/obsidian", tags=["Memory & Skills & MCP"])


@router.get("/status", response_model=ObsidianStatus)
async def get_obsidian_status(container: ContainerDep) -> ObsidianStatus:
    return await container.obsidian_indexer.get_status()


@router.put("/config", response_model=ObsidianStatus)
async def update_obsidian_config(
    body: ObsidianConfigRequest,
    container: ContainerDep,
) -> ObsidianStatus:
    try:
        return await container.obsidian_indexer.configure_vault(
            vault_path=body.vault_path,
            embedding_mode=body.embedding_mode,
            auto_reindex=body.auto_reindex,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_VAULT_PATH", "message": str(exc)},
        ) from exc


@router.post(
    "/reindex",
    response_model=ObsidianReindexResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reindex_obsidian(
    container: ContainerDep,
    body: ObsidianReindexRequest | None = None,
) -> ObsidianReindexResponse:
    full = body.full if body is not None else False
    return await container.obsidian_indexer.reindex_all(full=full)


@router.post("/search", response_model=ObsidianSearchResponse)
async def search_obsidian(
    body: ObsidianSearchRequest,
    container: ContainerDep,
) -> ObsidianSearchResponse:
    return await container.obsidian_search.search(
        query=body.query,
        tags=body.tags,
        folder=body.folder,
        mode=body.mode,
        limit=body.limit,
    )


@router.get("/notes", response_model=list[ObsidianNoteSummary])
async def list_obsidian_notes(
    container: ContainerDep,
    q: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> list[ObsidianNoteSummary]:
    return await container.obsidian_search.list_notes(query=q, limit=limit)


@router.get("/note", response_model=ObsidianNoteDetail)
async def read_obsidian_note(
    container: ContainerDep,
    rel_path: Annotated[str, Query(min_length=1)],
    section: Annotated[str | None, Query()] = None,
) -> ObsidianNoteDetail:
    try:
        return await container.obsidian_search.read_note(rel_path=rel_path, section=section)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "NOTE_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.put("/note", response_model=ObsidianNoteSaveResponse)
async def save_obsidian_note(
    body: ObsidianNoteSaveRequest,
    container: ContainerDep,
) -> ObsidianNoteSaveResponse:
    try:
        saved = await container.obsidian_search.save_note(
            raw_path=body.path,
            content=body.content,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_NOTE_PATH", "message": str(exc)},
        ) from exc

    await container.audit.log_event(
        event_type="OBSIDIAN_NOTE_SAVED",
        actor="user",
        severity=AuditSeverity.INFO,
        target_type="obsidian_note",
        target_id=saved.rel_path,
        payload={
            "created": saved.created,
            "chunks_count": saved.chunks_count,
        },
    )
    return saved


@router.get("/graph", response_model=ObsidianGraphResponse)
async def get_obsidian_graph(
    container: ContainerDep,
    max_nodes: Annotated[int, Query(ge=1, le=1000)] = 250,
) -> ObsidianGraphResponse:
    return await container.obsidian_search.build_graph(max_nodes=max_nodes)
