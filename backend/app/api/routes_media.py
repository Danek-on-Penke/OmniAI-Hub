"""Audio and video transcription REST routes (`POST /api/v1/media/transcribe`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.api.deps import ContainerDep
from app.core.security import PathSecurityError
from app.services.media_transcriber import (
    FfmpegMissingError,
    LocalWhisperUnavailableError,
    MediaAuthMissingError,
    MediaProcessingError,
    MediaStatusResponse,
    MediaTranscribeEngine,
    MediaTranscribeResponse,
    UnsupportedMediaError,
)

router = APIRouter(prefix="/api/v1/media", tags=["Media & Transcription"])


class _MediaTranscribeJsonBody(BaseModel):
    project_id: str | None = None
    path: str | None = None
    engine: MediaTranscribeEngine | None = None
    language: str | None = "auto"


@router.get("/status", response_model=MediaStatusResponse)
async def get_media_transcription_status(container: ContainerDep) -> MediaStatusResponse:
    return await container.media_transcriber.get_status()


@router.post("/transcribe", response_model=MediaTranscribeResponse)
async def transcribe_media(
    request: Request,
    container: ContainerDep,
) -> MediaTranscribeResponse:
    content_type = (request.headers.get("content-type") or "").lower()
    default_engine = (
        MediaTranscribeEngine.MOCK
        if container.settings.is_mock_enabled
        else MediaTranscribeEngine.CLOUD_FREE
    )

    upload_filename: str | None = None
    upload_bytes: bytes | None = None
    project_id: str | None = None
    rel_path: str | None = None
    engine: MediaTranscribeEngine = default_engine
    language: str | None = "auto"

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_file = form.get("file")
        if isinstance(raw_file, StarletteUploadFile):
            upload_filename = raw_file.filename
            try:
                upload_bytes = await raw_file.read()
            finally:
                await raw_file.close()
        raw_proj = form.get("project_id")
        raw_path = form.get("path")
        raw_engine = form.get("engine")
        raw_lang = form.get("language")
        project_id = str(raw_proj).strip() if raw_proj is not None and str(raw_proj).strip() else None
        rel_path = str(raw_path).strip() if raw_path is not None and str(raw_path).strip() else None
        language = str(raw_lang).strip() if raw_lang is not None and str(raw_lang).strip() else "auto"
        if raw_engine is not None and str(raw_engine).strip():
            try:
                engine = MediaTranscribeEngine(str(raw_engine).strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error_code": "INVALID_TRANSCRIBE_ENGINE", "message": f"Unsupported engine: {raw_engine}"},
                ) from exc
    else:
        try:
            body_raw = await request.json()
            parsed = _MediaTranscribeJsonBody.model_validate(body_raw)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error_code": "INVALID_MEDIA_REQUEST", "message": f"Invalid request payload: {exc}"},
            ) from exc
        project_id = parsed.project_id
        rel_path = parsed.path
        engine = parsed.engine or default_engine
        language = parsed.language or "auto"

    if engine == MediaTranscribeEngine.MOCK and not container.settings.is_mock_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "MOCK_DISABLED",
                "message": "Режим mock доступен только при включённом enable_mock / dev-режиме.",
            },
        )

    try:
        return await container.media_transcriber.transcribe(
            engine=engine,
            language=language,
            upload_filename=upload_filename,
            upload_bytes=upload_bytes,
            project_id=project_id,
            rel_path=rel_path,
        )
    except UnsupportedMediaError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "UNSUPPORTED_MEDIA_FORMAT", "message": str(exc)},
        ) from exc
    except PathSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MEDIA_FILE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except FfmpegMissingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error_code": "FFMPEG_NOT_FOUND", "message": str(exc)},
        ) from exc
    except LocalWhisperUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error_code": "LOCAL_WHISPER_NOT_INSTALLED", "message": str(exc)},
        ) from exc
    except MediaAuthMissingError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MEDIA_KEY_MISSING", "message": str(exc)},
        ) from exc
    except MediaProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error_code": "MEDIA_TRANSCRIBE_FAILED", "message": str(exc)},
        ) from exc
