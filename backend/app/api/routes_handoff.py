# ruff: noqa: RUF001
"""REST & WebSocket endpoints for Extension Pairing (/api/v1/auth/*) and Browser Handoff (/api/v1/handoff/*)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from app.api.deps import ContainerDep, get_ws_container
from app.api.middleware import extract_chrome_extension_id
from app.api.routes_chat import _start_completion
from app.core.models import (
    ChatPromptRequest,
    HandoffClientInfo,
    HandoffClipAction,
    HandoffClipRequest,
    HandoffClipResponse,
    HandoffSessionCreateRequest,
    HandoffSessionItem,
    HandoffSessionStatus,
    HandoffSessionSubmitRequest,
    HandoffTokenRequest,
    HandoffTokenResponse,
    PairingExchangeRequest,
    PairingExchangeResponse,
    PairingStartResponse,
    PipelineRunCreateRequest,
)
from app.core.security import PathSecurityError
from app.handoff.service import (
    HandoffAuthError,
    HandoffConflictError,
    HandoffNotFoundError,
    HandoffPairingError,
    HandoffTokenRecord,
)
from app.pipelines.registry import PipelineInputError, PipelineNotFoundError

router = APIRouter(prefix="/api/v1")


def _clip_to_pipeline_inputs(pipeline_id: str, req: HandoffClipRequest) -> dict[str, Any]:
    text = (req.selected_text or req.page_excerpt or req.title or req.url or "").strip()
    title = (req.title or "Веб-клиппинг").strip()
    if pipeline_id in {"slides_deck", "presentations_builder"}:
        return {"topic": f"{title}: {text[:500]}".strip(": ")}
    if pipeline_id in {"tts_voiceover", "voice_clone_tts"}:
        return {"text": text or title}
    if pipeline_id == "deep_research_obsidian":
        return {"research_question": f"{title} — {text[:400]}".strip(" —")}
    if pipeline_id == "media_storyboard":
        return {"concept": f"{title}: {text[:400]}".strip(": ")}
    if pipeline_id == "music_audio_studio":
        return {"mood_idea": text[:300] or title}
    if pipeline_id == "audio_transcribe_to_md":
        return {}
    return {"topic": f"{title}: {text[:500]}".strip(": ")}


@router.post("/auth/pairing/start", response_model=PairingStartResponse, tags=["Auth"])
async def auth_pairing_start(container: ContainerDep) -> PairingStartResponse:
    return await container.handoff_service.start_pairing()


@router.post("/auth/pairing/exchange", response_model=PairingExchangeResponse, tags=["Auth"])
async def auth_pairing_exchange(
    body: PairingExchangeRequest,
    request: Request,
    container: ContainerDep,
) -> PairingExchangeResponse:
    ext_id = extract_chrome_extension_id(request.headers.get("origin"))
    try:
        return await container.handoff_service.exchange_pairing(
            body,
            origin_extension_id=ext_id,
        )
    except HandoffPairingError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "PAIRING_FAILED", "message": str(exc)},
        ) from exc


@router.post("/auth/handoff-token", response_model=HandoffTokenResponse, tags=["Auth"])
async def auth_handoff_token(
    body: HandoffTokenRequest,
    request: Request,
    container: ContainerDep,
) -> HandoffTokenResponse:
    ext_id = extract_chrome_extension_id(request.headers.get("origin"))
    try:
        return await container.handoff_service.issue_handoff_token(
            body,
            origin_extension_id=ext_id,
        )
    except HandoffAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error_code": "HANDOFF_AUTH_FAILED", "message": str(exc)},
        ) from exc


@router.get("/handoff/clients", response_model=list[HandoffClientInfo], tags=["Browser Handoff"])
async def handoff_clients_list(container: ContainerDep) -> list[HandoffClientInfo]:
    return await container.handoff_service.list_clients()


@router.delete(
    "/handoff/clients/{client_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Browser Handoff"],
)
async def handoff_clients_delete(client_id: str, container: ContainerDep) -> Response:
    revoked = await container.handoff_service.revoke_client(client_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "HANDOFF_CLIENT_NOT_FOUND", "message": f"Client {client_id!r} not found"},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/handoff/sessions", response_model=list[HandoffSessionItem], tags=["Browser Handoff"])
async def handoff_sessions_list(
    container: ContainerDep,
    status_filter: Annotated[HandoffSessionStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[HandoffSessionItem]:
    return await container.handoff_service.list_sessions(status=status_filter, limit=limit)


@router.post(
    "/handoff/sessions",
    response_model=HandoffSessionItem,
    status_code=status.HTTP_201_CREATED,
    tags=["Browser Handoff"],
)
async def handoff_sessions_create(
    body: HandoffSessionCreateRequest,
    container: ContainerDep,
) -> HandoffSessionItem:
    return await container.handoff_service.create_session_from_request(body)


@router.post(
    "/handoff/sessions/{session_id}/submit",
    response_model=HandoffSessionItem,
    tags=["Browser Handoff"],
)
async def handoff_sessions_submit(
    session_id: str,
    body: HandoffSessionSubmitRequest,
    request: Request,
    container: ContainerDep,
) -> HandoffSessionItem:
    token_rec = request.scope.get("omniai_handoff_client")
    client_id = token_rec.client_id if isinstance(token_rec, HandoffTokenRecord) else None
    try:
        return await container.handoff_service.submit_session_result(
            session_id,
            result=body.result,
            fallback_clipboard=body.fallback_clipboard,
            client_id=client_id,
        )
    except HandoffNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "HANDOFF_SESSION_NOT_FOUND", "message": str(exc)},
        ) from exc
    except HandoffConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "HANDOFF_INVALID_STATE", "message": str(exc)},
        ) from exc


@router.post(
    "/handoff/sessions/{session_id}/cancel",
    response_model=HandoffSessionItem,
    tags=["Browser Handoff"],
)
async def handoff_sessions_cancel(
    session_id: str,
    container: ContainerDep,
) -> HandoffSessionItem:
    try:
        return await container.handoff_service.cancel_session(session_id)
    except HandoffNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "HANDOFF_SESSION_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post("/handoff/clip", response_model=HandoffClipResponse, tags=["Browser Handoff"])
async def handoff_clip(
    body: HandoffClipRequest,
    container: ContainerDep,
) -> HandoffClipResponse:
    if body.action == HandoffClipAction.SAVE_TO_OBSIDIAN:
        try:
            rel_path = await container.handoff_service.save_clip_to_obsidian(
                title=body.title,
                url=body.url,
                selected_text=body.selected_text,
                page_excerpt=body.page_excerpt,
                tags=body.tags,
                folder=body.folder,
            )
            return HandoffClipResponse(
                action=body.action,
                status="saved",
                detail=f"Сохранено в Obsidian Vault: {rel_path}",
                obsidian_rel_path=rel_path,
            )
        except PathSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error_code": "PATH_SECURITY_ERROR", "message": str(exc)},
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error_code": "CLIP_SAVE_FAILED", "message": str(exc)},
            ) from exc

    if body.action == HandoffClipAction.SEND_TO_CHAT:
        snippet = (body.selected_text or body.page_excerpt or "").strip()
        if not snippet:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error_code": "EMPTY_CLIP", "message": "selected_text or page_excerpt is required"},
            )
        title_part = f" ({body.title})" if body.title else ""
        url_part = f"\nИсточник: {body.url}" if body.url else ""
        prompt = f"Разбери фрагмент веб-страницы{title_part}{url_part}:\n\n{snippet}"
        chat_req = ChatPromptRequest(
            prompt=prompt,
            cost_preference=body.cost_preference,
        )
        accepted = await _start_completion(container=container, req=chat_req)
        return HandoffClipResponse(
            action=body.action,
            status="dispatched_to_chat",
            detail="Фрагмент отправлен в чат OmniAI Hub",
            conversation_id=accepted.conversation_id,
            message_id=accepted.message_id,
        )

    # action == RUN_PIPELINE
    target_pid = (body.pipeline_id or "author_style_text").strip()
    try:
        run_inputs = _clip_to_pipeline_inputs(target_pid, body)
        run = await container.pipeline_runner.create_and_start_run(
            target_pid,
            PipelineRunCreateRequest(inputs=run_inputs),
            actor="extension",
        )
        return HandoffClipResponse(
            action=body.action,
            status="pipeline_started",
            detail=f"Запущен пайплайн {run.pipeline_id}",
            pipeline_run_id=run.id,
        )
    except PipelineNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "PIPELINE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except PipelineInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "INVALID_PIPELINE_INPUT", "message": str(exc)},
        ) from exc


@router.websocket("/handoff/ws")
async def handoff_websocket(websocket: WebSocket) -> None:
    container = get_ws_container(websocket)
    token_rec = websocket.scope.get("omniai_handoff_client")
    if not isinstance(token_rec, HandoffTokenRecord):
        token_rec = HandoffTokenRecord(
            token="",
            client_id="admin_boot",
            pinned_extension_id=container.settings.pinned_extension_id,
            expires_monotonic=0.0,
            expires_iso="",
        )
    await container.handoff_service.register_extension_ws(websocket, token_rec)
    try:
        while True:
            raw = await websocket.receive_text()
            await container.handoff_service.handle_extension_ws_message(websocket, raw)
    except WebSocketDisconnect:
        await container.handoff_service.unregister_extension_ws(websocket)
    except Exception:
        await container.handoff_service.unregister_extension_ws(websocket)
