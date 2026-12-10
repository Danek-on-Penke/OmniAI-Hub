"""Canonical MCP Hub Pydantic contracts and JSON-RPC 2.0 wire schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.models import (
    LocalMcpServerInfo,
    McpDirection,
    McpHealthStatus,
    McpServerCreateRequest,
    McpServerStatus,
    McpServerUpdateRequest,
    McpSyncResponse,
    McpToolCallRequest,
    McpToolCallResult,
    McpToolInfo,
    McpToolPatchRequest,
    McpToolsCallDirectRequest,
    McpToolsListResponse,
    McpTransport,
)

DEFAULT_MCP_TOOL_TIMEOUT_SECONDS = 30.0
MAX_MCP_TOOL_RESPONSE_BYTES = 512 * 1024

BUILTIN_PUBLISHED_TOOL_NAMES: tuple[str, ...] = (
    "obsidian_search",
    "obsidian_read_note",
    "obsidian_write_note",
    "omniai_list_skills",
    "omniai_route_prompt",
)


class JsonRpcError(BaseModel):
    code: int
    message: str
    data: Any = None


class JsonRpcRequest(BaseModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    method: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class JsonRpcResponse(BaseModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    result: Any = None
    error: JsonRpcError | None = None


__all__ = [
    "BUILTIN_PUBLISHED_TOOL_NAMES",
    "DEFAULT_MCP_TOOL_TIMEOUT_SECONDS",
    "MAX_MCP_TOOL_RESPONSE_BYTES",
    "JsonRpcError",
    "JsonRpcRequest",
    "JsonRpcResponse",
    "LocalMcpServerInfo",
    "McpDirection",
    "McpHealthStatus",
    "McpServerCreateRequest",
    "McpServerStatus",
    "McpServerUpdateRequest",
    "McpSyncResponse",
    "McpToolCallRequest",
    "McpToolCallResult",
    "McpToolInfo",
    "McpToolPatchRequest",
    "McpToolsCallDirectRequest",
    "McpToolsListResponse",
    "McpTransport",
]
