"""REST routes for bidirectional MCP server/client management and guarded tool calls."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import ContainerDep
from app.core.models import (
    LocalMcpServerInfo,
    McpServerCreateRequest,
    McpServerStatus,
    McpToolCallRequest,
    McpToolCallResult,
    McpToolInfo,
)
from app.mcp.client_manager import (
    GuardrailBlockedError,
    McpConflictError,
    McpServerNotFoundError,
    McpValidationError,
)
from app.mcp.local_server import describe_local_mcp_server

router = APIRouter(prefix="/api/v1/mcp", tags=["Memory & Skills & MCP"])


@router.get("/local", response_model=LocalMcpServerInfo)
async def get_local_mcp_info(container: ContainerDep) -> LocalMcpServerInfo:
    return await describe_local_mcp_server(
        mcp_server=container.local_mcp_bundle.mcp_server,
        settings=container.settings,
    )


@router.get("/servers", response_model=list[McpServerStatus])
async def list_mcp_servers(container: ContainerDep) -> list[McpServerStatus]:
    return await container.mcp_client_manager.list_servers()


@router.post("/servers", response_model=McpServerStatus, status_code=status.HTTP_201_CREATED)
async def register_mcp_server(
    body: McpServerCreateRequest,
    container: ContainerDep,
) -> McpServerStatus:
    try:
        return await container.mcp_client_manager.register_server(body)
    except GuardrailBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": exc.error_code, "message": str(exc)},
        ) from exc
    except McpConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "MCP_SERVER_EXISTS", "message": str(exc)},
        ) from exc
    except (McpValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MCP_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.delete("/servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mcp_server(server_id: str, container: ContainerDep) -> None:
    try:
        await container.mcp_client_manager.delete_server(server_id)
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_SERVER_NOT_FOUND", "message": str(exc)},
        ) from exc
    except McpValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MCP_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.post("/servers/{server_id}/reconnect", response_model=McpServerStatus)
async def reconnect_mcp_server(server_id: str, container: ContainerDep) -> McpServerStatus:
    try:
        return await container.mcp_client_manager.reconnect_server(server_id)
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_SERVER_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get("/servers/{server_id}/tools", response_model=list[McpToolInfo])
async def list_mcp_server_tools(server_id: str, container: ContainerDep) -> list[McpToolInfo]:
    try:
        return await container.mcp_client_manager.list_tools(server_id)
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_SERVER_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post("/servers/{server_id}/call", response_model=McpToolCallResult)
async def call_mcp_server_tool(
    server_id: str,
    body: McpToolCallRequest,
    container: ContainerDep,
) -> McpToolCallResult:
    try:
        return await container.mcp_client_manager.call_tool(server_id=server_id, body=body)
    except GuardrailBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": exc.error_code, "message": str(exc)},
        ) from exc
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_OR_APPROVAL_NOT_FOUND", "message": str(exc)},
        ) from exc
    except McpValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MCP_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
