"""501 Not Implemented stubs for future-stage OpenAPI endpoints (Stages 2-5)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

router = APIRouter(prefix="/api/v1")


def _not_implemented(feature: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail={
            "error_code": "NOT_IMPLEMENTED",
            "message": f"{feature} is scheduled for a later implementation stage (Stages 2-5).",
        },
    )


@router.post("/auth/pairing/start", tags=["Auth"])
async def auth_pairing_start() -> None:
    _not_implemented("Browser extension pairing")


@router.post("/auth/pairing/exchange", tags=["Auth"])
async def auth_pairing_exchange() -> None:
    _not_implemented("Browser extension pairing exchange")


@router.post("/auth/handoff-token", tags=["Auth"])
async def auth_handoff_token() -> None:
    _not_implemented("Browser handoff token exchange")


@router.get("/handoff/clients", tags=["Browser Handoff"])
async def handoff_clients_list() -> None:
    _not_implemented("Browser Handoff")


@router.delete("/handoff/clients/{client_id}", tags=["Browser Handoff"])
async def handoff_clients_delete(client_id: str) -> None:
    del client_id
    _not_implemented("Browser Handoff")


@router.get("/handoff/sessions", tags=["Browser Handoff"])
async def handoff_sessions_list() -> None:
    _not_implemented("Browser Handoff")


@router.post("/handoff/sessions", tags=["Browser Handoff"])
async def handoff_sessions_create() -> None:
    _not_implemented("Browser Handoff")


@router.post("/handoff/sessions/{session_id}/submit", tags=["Browser Handoff"])
async def handoff_sessions_submit(session_id: str) -> None:
    del session_id
    _not_implemented("Browser Handoff")


@router.get("/projects", tags=["Projects"])
async def projects_list() -> None:
    _not_implemented("Projects management")


@router.post("/projects", tags=["Projects"])
async def projects_create() -> None:
    _not_implemented("Projects management")


@router.post("/projects/{project_id}/activate", tags=["Projects"])
async def projects_activate(project_id: str) -> None:
    del project_id
    _not_implemented("Projects management")


@router.get("/orchestrator/runs", tags=["Code Orchestrator"])
async def orchestrator_runs_list() -> None:
    _not_implemented("Code Orchestrator")


@router.post("/orchestrator/runs", tags=["Code Orchestrator"])
async def orchestrator_runs_create() -> None:
    _not_implemented("Code Orchestrator")


@router.get("/orchestrator/runs/{run_id}", tags=["Code Orchestrator"])
async def orchestrator_run_get(run_id: str) -> None:
    del run_id
    _not_implemented("Code Orchestrator")


@router.post("/orchestrator/runs/{run_id}/approve", tags=["Code Orchestrator"])
async def orchestrator_run_approve(run_id: str) -> None:
    del run_id
    _not_implemented("Code Orchestrator")


@router.post("/orchestrator/runs/{run_id}/merge", tags=["Code Orchestrator"])
async def orchestrator_run_merge(run_id: str) -> None:
    del run_id
    _not_implemented("Code Orchestrator")


@router.post("/orchestrator/runs/{run_id}/rollback", tags=["Code Orchestrator"])
async def orchestrator_run_rollback(run_id: str) -> None:
    del run_id
    _not_implemented("Code Orchestrator")


@router.get("/pipelines", tags=["Pipelines & Artifacts"])
async def pipelines_list() -> None:
    _not_implemented("Multimodal Pipelines")


@router.post("/pipelines/{pipeline_id}/run", tags=["Pipelines & Artifacts"])
async def pipelines_run(pipeline_id: str) -> None:
    del pipeline_id
    _not_implemented("Multimodal Pipelines")


@router.get("/pipelines/runs/{pipeline_run_id}", tags=["Pipelines & Artifacts"])
async def pipelines_run_get(pipeline_run_id: str) -> None:
    del pipeline_run_id
    _not_implemented("Multimodal Pipelines")


@router.get("/artifacts", tags=["Pipelines & Artifacts"])
async def artifacts_list() -> None:
    _not_implemented("Artifact Store")


@router.patch("/artifacts/{artifact_id}", tags=["Pipelines & Artifacts"])
async def artifacts_pin(artifact_id: str) -> None:
    del artifact_id
    _not_implemented("Artifact Store")


@router.get("/artifacts/{artifact_id}/download", tags=["Pipelines & Artifacts"])
async def artifacts_download(artifact_id: str) -> None:
    del artifact_id
    _not_implemented("Artifact Store")


@router.get("/memory/obsidian/status", tags=["Memory & Skills & MCP"])
async def obsidian_status() -> None:
    _not_implemented("Obsidian RAG")


@router.post("/memory/obsidian/reindex", tags=["Memory & Skills & MCP"])
async def obsidian_reindex() -> None:
    _not_implemented("Obsidian RAG")


@router.post("/memory/obsidian/search", tags=["Memory & Skills & MCP"])
async def obsidian_search() -> None:
    _not_implemented("Obsidian RAG")


@router.get("/skills", tags=["Memory & Skills & MCP"])
async def skills_list() -> None:
    _not_implemented("Skills loader")


@router.get("/skills/{skill_name}", tags=["Memory & Skills & MCP"])
async def skills_get(skill_name: str) -> None:
    del skill_name
    _not_implemented("Skills loader")


@router.put("/skills/{skill_name}", tags=["Memory & Skills & MCP"])
async def skills_put(skill_name: str) -> None:
    del skill_name
    _not_implemented("Skills loader")


@router.get("/mcp/servers", tags=["Memory & Skills & MCP"])
async def mcp_servers_list() -> None:
    _not_implemented("MCP client/server")


@router.post("/mcp/servers", tags=["Memory & Skills & MCP"])
async def mcp_servers_create() -> None:
    _not_implemented("MCP client/server")


@router.post("/mcp/servers/{server_id}/reconnect", tags=["Memory & Skills & MCP"])
async def mcp_servers_reconnect(server_id: str) -> None:
    del server_id
    _not_implemented("MCP client/server")


@router.get("/approvals", tags=["Approvals & Audit"])
async def approvals_list() -> None:
    _not_implemented("HITL Approvals")


@router.post("/approvals/{approval_id}/resolve", tags=["Approvals & Audit"])
async def approvals_resolve(approval_id: str) -> None:
    del approval_id
    _not_implemented("HITL Approvals")
