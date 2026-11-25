"""REST routes for .agents/skills/ Progressive Disclosure management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.models import (
    SkillCreateRequest,
    SkillDetail,
    SkillHeader,
    SkillPutRequest,
    SkillReferenceResponse,
    SkillTemplateResponse,
)
from app.core.security import PathSecurityError
from app.skills.skill_loader import SkillConflictError, SkillValidationError

router = APIRouter(prefix="/api/v1/skills", tags=["Memory & Skills & MCP"])


@router.get("", response_model=list[SkillHeader])
async def list_skills(container: ContainerDep) -> list[SkillHeader]:
    return await container.skill_loader.sync_and_list_headers()


@router.post("", response_model=SkillDetail, status_code=status.HTTP_201_CREATED)
async def create_skill(
    body: SkillCreateRequest,
    container: ContainerDep,
) -> SkillDetail:
    try:
        return await container.skill_loader.create_skill(
            name=body.name,
            description=body.description,
            version=body.version,
            categories=body.categories,
            triggers=body.triggers,
            markdown_content=body.markdown_content,
        )
    except SkillConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "SKILL_EXISTS", "message": str(exc)},
        ) from exc
    except (SkillValidationError, PathSecurityError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "SKILL_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.get("/template", response_model=SkillTemplateResponse)
async def get_skill_template(container: ContainerDep) -> SkillTemplateResponse:
    return SkillTemplateResponse(
        markdown_content=container.skill_loader.get_template_markdown()
    )


@router.get("/{skill_name}", response_model=SkillDetail)
async def get_skill(skill_name: str, container: ContainerDep) -> SkillDetail:
    try:
        detail = await container.skill_loader.load_skill(skill_name)
    except SkillValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "SKILL_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "SKILL_NOT_FOUND", "message": f"Skill {skill_name!r} not found"},
        )
    return detail


@router.put("/{skill_name}", response_model=SkillDetail)
async def put_skill(
    skill_name: str,
    body: SkillPutRequest,
    container: ContainerDep,
) -> SkillDetail:
    try:
        return await container.skill_loader.put_skill(
            skill_name=skill_name,
            markdown_content=body.markdown_content,
        )
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except SkillValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "SKILL_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.get("/{skill_name}/reference", response_model=SkillReferenceResponse)
async def read_skill_reference(
    skill_name: str,
    container: ContainerDep,
    path: Annotated[str, Query(min_length=1)],
) -> SkillReferenceResponse:
    try:
        content = container.skill_loader.read_reference(skill_name, path)
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except SkillValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "SKILL_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "REFERENCE_NOT_FOUND", "message": str(exc)},
        ) from exc

    return SkillReferenceResponse(
        skill_name=skill_name,
        rel_path=path.replace("\\", "/"),
        content=content,
    )
