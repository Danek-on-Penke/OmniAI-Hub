"""REST routes for bidirectional MCP Hub management, tool toggles, and guarded tool calls."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import ContainerDep
from app.core.models import (
    LocalMcpServerInfo,
    McpServerCreateRequest,
    McpServerStatus,
    McpServerUpdateRequest,
    McpToolCallRequest,
    McpToolCallResult,
    McpToolInfo,
    McpToolPatchRequest,
    McpToolsCallDirectRequest,
)
from app.mcp.client_manager import (
    GuardrailBlockedError,
    McpConflictError,
    McpServerNotFoundError,
    McpToolNotFoundError,
    McpValidationError,
)
from app.mcp.server import describe_stage7b_local_mcp_server

router = APIRouter(prefix="/api/v1/mcp", tags=["Memory & Skills & MCP"])


@router.get("/local", response_model=LocalMcpServerInfo)
async def get_local_mcp_info(container: ContainerDep) -> LocalMcpServerInfo:
    return await describe_stage7b_local_mcp_server(
        mcp_server=container.local_mcp_bundle.mcp_server,
        settings=container.settings,
        device_auth=container.device_auth,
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


@router.put("/servers/{server_id}", response_model=McpServerStatus)
async def update_mcp_server(
    server_id: str,
    body: McpServerUpdateRequest,
    container: ContainerDep,
) -> McpServerStatus:
    try:
        return await container.mcp_client_manager.update_server(server_id, body)
    except GuardrailBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": exc.error_code, "message": str(exc)},
        ) from exc
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_SERVER_NOT_FOUND", "message": str(exc)},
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


@router.post("/servers/{server_id}/sync", response_model=McpServerStatus)
async def sync_mcp_server(server_id: str, container: ContainerDep) -> McpServerStatus:
    try:
        return await container.mcp_client_manager.sync_server(server_id)
    except McpServerNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_SERVER_NOT_FOUND", "message": str(exc)},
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


@router.get("/tools", response_model=list[McpToolInfo])
async def list_all_mcp_tools(
    container: ContainerDep,
    server_id: str | None = Query(default=None),
    enabled_only: bool = Query(default=False),
) -> list[McpToolInfo]:
    return await container.mcp_client_manager.list_all_tools(
        server_id=server_id,
        enabled_only=enabled_only,
    )


@router.patch("/tools/{tool_id}", response_model=McpToolInfo)
async def patch_mcp_tool(
    tool_id: str,
    body: McpToolPatchRequest,
    container: ContainerDep,
) -> McpToolInfo:
    try:
        return await container.mcp_client_manager.patch_tool(tool_id, body)
    except McpToolNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_TOOL_NOT_FOUND", "message": str(exc)},
        ) from exc
    except McpValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MCP_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.post("/tools/call", response_model=McpToolCallResult)
async def call_mcp_tool_direct(
    body: McpToolsCallDirectRequest,
    container: ContainerDep,
) -> McpToolCallResult:
    try:
        if body.tool_id:
            return await container.mcp_client_manager.call_tool_by_id(
                tool_id=body.tool_id,
                arguments=body.arguments,
                approval_id=body.approval_id,
            )
        if not body.server_id or not body.tool_name:
            raise McpValidationError("Provide either 'tool_id' or both 'server_id' and 'tool_name'.")
        return await container.mcp_client_manager.call_tool(
            server_id=body.server_id,
            body=McpToolCallRequest(
                tool_name=body.tool_name,
                arguments=body.arguments,
                approval_id=body.approval_id,
            ),
        )
    except GuardrailBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": exc.error_code, "message": str(exc)},
        ) from exc
    except (McpToolNotFoundError, McpServerNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "MCP_TOOL_OR_SERVER_NOT_FOUND", "message": str(exc)},
        ) from exc
    except McpValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "MCP_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
