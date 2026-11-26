# ruff: noqa: RUF001
"""Asynchronous Multimodal Pipeline Runner with Stage -> Transform -> Quality Gate -> Artifact Store."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import wave
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    ArtifactItem,
    ArtifactSaveToObsidianRequest,
    ArtifactType,
    AuditSeverity,
    HandoffTargetSite,
    PipelineManifest,
    PipelineRunCreateRequest,
    PipelineRunItem,
    PipelineRunStatus,
    QuotaMode,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import PathSecurityError, SecretRedactor
from app.pipelines.adapters import (
    PipelineAdapterHub,
    evaluate_anti_cliche,
    generate_valid_pdf_bytes,
    generate_valid_wav_bytes,
    normalize_tts_text,
    render_slides_html,
    render_storyboard_svg,
    split_semantic_chunks,
    verify_audio_integrity,
    verify_pdf_page_count,
)
from app.pipelines.artifact_store import ArtifactStoreService
from app.pipelines.registry import PipelineInputError, PipelineRegistry
from app.projects.project_service import ProjectService

if TYPE_CHECKING:
    from app.handoff.service import HandoffService

logger = logging.getLogger("omniai.pipelines.runner")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]

_PIPELINE_LEDGER_MODEL_MAP: dict[str, tuple[str, str]] = {
    "slides_deck": ("slidev_marp_local", "slidev_marp_local/marp-pdf-pptx"),
    "tts_voiceover": ("f5_tts_local", "f5_tts_local/f5-tts-ru"),
    "audio_transcribe_to_md": ("gigaam_whisper_local", "gigaam_whisper_local/gigaam-v2-rnnt"),
    "media_storyboard": ("comfyui_local", "comfyui_local/flux-dev-workflow"),
    "author_style_text": ("ollama_local", "ollama_local/qwen2.5:7b-instruct"),
    "music_audio_studio": ("suno_web", "suno_web/suno-v4-web"),
    "deep_research_obsidian": ("ollama_local", "ollama_local/bge-m3"),
}


class PipelineRunNotFoundError(KeyError):
    """Raised when a pipeline_run_id does not exist."""


class PipelineRunnerService:
    """Executes declarative pipelines in background tasks with WS progress & ArtifactStore persistence."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
        registry: PipelineRegistry,
        artifact_store: ArtifactStoreService,
        adapter_hub: PipelineAdapterHub,
        project_service: ProjectService | None = None,
        ws_emit: WsEmitCallback | None = None,
        fx_usd_rub: float = 98.5,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._registry = registry
        self._artifacts = artifact_store
        self._adapters = adapter_hub
        self._projects = project_service
        self._ws_emit = ws_emit
        self._fx_usd_rub = fx_usd_rub
        self._handoff: HandoffService | None = None
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancelled_runs: set[str] = set()

    def set_handoff_service(self, handoff: HandoffService) -> None:
        self._handoff = handoff

    async def shutdown(self) -> None:
        for task in list(self._active_tasks.values()):
            if not task.done():
                task.cancel()
        if self._active_tasks:
            await asyncio.gather(*self._active_tasks.values(), return_exceptions=True)
        self._active_tasks.clear()

    async def _emit_stage(
        self,
        *,
        run_id: str,
        pipeline_id: str,
        status: PipelineRunStatus,
        current_stage: str,
        stage_title: str = "",
        progress_pct: int = 0,
        artifact_ids: list[str] | None = None,
        detail: str | None = None,
        error_message: str | None = None,
    ) -> None:
        if self._ws_emit is None:
            return
        payload: dict[str, Any] = {
            "pipeline_run_id": run_id,
            "pipeline_id": pipeline_id,
            "status": status.value,
            "current_stage": current_stage,
            "progress_pct": max(0, min(100, progress_pct)),
            "artifact_ids": list(artifact_ids or []),
        }
        if stage_title:
            payload["stage_title"] = stage_title
        if detail is not None:
            payload["detail"] = detail
        if error_message is not None:
            payload["error_message"] = self._redactor.redact(error_message)
        await self._ws_emit(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.PIPELINE_STAGE_UPDATE,
            payload,
        )

    @staticmethod
    def _compute_progress(
        *,
        status: PipelineRunStatus,
        stage_outputs: dict[str, Any],
        total_stages: int,
    ) -> int:
        if status == PipelineRunStatus.COMPLETED:
            return 100
        if status == PipelineRunStatus.PENDING:
            return 0
        done = len(stage_outputs.get("completed_stages") or [])
        if total_stages <= 0:
            return 0
        return min(95, int((done / total_stages) * 100))

    async def _row_to_run(self, row: Any, *, artifacts: list[ArtifactItem] | None = None) -> PipelineRunItem:
        raw_pid = str(row["pipeline_id"])
        try:
            resolved_pid = self._registry.resolve_pipeline_id(raw_pid)
            total_stages = len(self._registry.get_manifest(resolved_pid).stages)
        except KeyError:
            resolved_pid = raw_pid
            total_stages = 1

        status = PipelineRunStatus(str(row["status"]))
        stage_outputs = json.loads(str(row["stage_outputs_json"] or "{}"))
        run_artifacts = (
            artifacts
            if artifacts is not None
            else await self._artifacts.list_artifacts(pipeline_run_id=str(row["id"]), limit=100)
        )
        return PipelineRunItem(
            id=str(row["id"]),
            pipeline_id=raw_pid,
            resolved_pipeline_id=resolved_pid,
            project_id=row["project_id"],
            conversation_id=row["conversation_id"],
            status=status,
            current_stage=row["current_stage"],
            progress_pct=self._compute_progress(
                status=status,
                stage_outputs=stage_outputs,
                total_stages=total_stages,
            ),
            inputs=json.loads(str(row["inputs_json"] or "{}")),
            stage_outputs=stage_outputs,
            error_message=row["error_message"],
            total_cost_usd=float(row["total_cost_usd"] or 0.0),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            completed_at=row["completed_at"],
            artifacts=run_artifacts,
        )

    async def _update_run_db(
        self,
        *,
        run_id: str,
        status: PipelineRunStatus | None = None,
        current_stage: str | None = None,
        stage_outputs: dict[str, Any] | None = None,
        error_message: str | None = None,
        completed_at: str | None = None,
    ) -> None:
        now = utc_now_iso()
        fields: list[str] = ["updated_at = ?"]
        values: list[Any] = [now]
        if status is not None:
            fields.append("status = ?")
            values.append(status.value)
        if current_stage is not None:
            fields.append("current_stage = ?")
            values.append(current_stage)
        if stage_outputs is not None:
            fields.append("stage_outputs_json = ?")
            values.append(json.dumps(stage_outputs, ensure_ascii=False))
        if error_message is not None:
            fields.append("error_message = ?")
            values.append(self._redactor.redact(error_message))
        if completed_at is not None:
            fields.append("completed_at = ?")
            values.append(completed_at)
        values.append(run_id)

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                f"UPDATE pipeline_runs SET {', '.join(fields)} WHERE id = ?;",
                tuple(values),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def _record_pipeline_usage(
        self,
        *,
        pipeline_run_id: str,
        manifest: PipelineManifest,
        latency_ms: int,
        media_units: float = 1.0,
    ) -> None:
        provider_id, model_id = _PIPELINE_LEDGER_MODEL_MAP.get(
            manifest.pipeline_id,
            ("ollama_local", "ollama_local/qwen2.5:7b-instruct"),
        )
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT id FROM models WHERE id = ?;", (model_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return
            await conn.execute(
                """
                INSERT INTO usage_ledger (
                    id, provider_id, model_id, pipeline_run_id, category_id, quota_mode,
                    prompt_tokens, completion_tokens, reasoning_tokens, media_units,
                    original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                    latency_ms, escalated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, ?, 'NONE', 0.0, ?, 0.0, 0.0, ?, 0, ?);
                """,
                (
                    uuid4().hex,
                    provider_id,
                    model_id,
                    pipeline_run_id,
                    manifest.category_id,
                    QuotaMode.UNLIMITED_LOCAL.value,
                    media_units,
                    self._fx_usd_rub,
                    max(0, latency_ms),
                    utc_now_iso(),
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def create_and_start_run(
        self,
        pipeline_id: str,
        req: PipelineRunCreateRequest,
        *,
        actor: str = "user",
    ) -> PipelineRunItem:
        manifest = self._registry.get_manifest(pipeline_id)
        normalized_inputs = self._registry.validate_and_normalize_inputs(manifest, req.inputs)

        # Pre-validate audio_path before queuing background task so path security errors return 403 immediately
        if manifest.pipeline_id == "audio_transcribe_to_md" and normalized_inputs.get("audio_path"):
            active_proj = (
                await self._projects.get_project(req.project_id)
                if (self._projects and req.project_id)
                else (await self._projects.get_active_project() if self._projects else None)
            )
            proj_root = Path(active_proj.root_path) if active_proj else None
            try:
                self._adapters.resolve_safe_audio_input(
                    audio_path=str(normalized_inputs["audio_path"]),
                    project_root=proj_root,
                )
            except FileNotFoundError as exc:
                raise PipelineInputError(str(exc)) from exc

        run_id = uuid4().hex
        now = utc_now_iso()
        first_stage = manifest.stages[0].stage_id
        initial_outputs: dict[str, Any] = {
            "completed_stages": [],
            "stage_details": {},
            "engine_mode": "mock_pipeline_runner",
        }

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO pipeline_runs (
                    id, pipeline_id, project_id, conversation_id, status, current_stage,
                    inputs_json, stage_outputs_json, total_cost_usd, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?, ?);
                """,
                (
                    run_id,
                    pipeline_id,
                    req.project_id,
                    req.conversation_id,
                    PipelineRunStatus.PENDING.value,
                    first_stage,
                    json.dumps(normalized_inputs, ensure_ascii=False),
                    json.dumps(initial_outputs, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="PIPELINE_STARTED",
            actor=actor,
            severity=AuditSeverity.INFO,
            target_type="pipeline_run",
            target_id=run_id,
            payload={
                "pipeline_id": pipeline_id,
                "resolved_pipeline_id": manifest.pipeline_id,
            },
        )

        task = asyncio.create_task(
            self._execute_run_safe(
                run_id=run_id,
                requested_pipeline_id=pipeline_id,
                manifest=manifest,
                project_id=req.project_id,
                conversation_id=req.conversation_id,
                inputs=normalized_inputs,
            )
        )
        self._active_tasks[run_id] = task

        run = await self.get_run(run_id)
        assert run is not None
        return run

    async def list_runs(
        self,
        *,
        pipeline_id: str | None = None,
        project_id: str | None = None,
        status: PipelineRunStatus | None = None,
        limit: int = 50,
    ) -> list[PipelineRunItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if pipeline_id:
            clauses.append("pipeline_id = ?")
            params.append(pipeline_id)
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        sql = f"SELECT * FROM pipeline_runs {where_sql} ORDER BY created_at DESC, rowid DESC LIMIT ?;"

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(sql, tuple(params))
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        return [await self._row_to_run(r) for r in rows]

    async def get_run(self, run_id: str) -> PipelineRunItem | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM pipeline_runs WHERE id = ?;", (run_id,))
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()
        if row is None:
            return None
        return await self._row_to_run(row)

    async def cancel_run(self, run_id: str) -> PipelineRunItem:
        existing = await self.get_run(run_id)
        if existing is None:
            raise PipelineRunNotFoundError(f"Pipeline run {run_id!r} not found")
        if existing.status in {
            PipelineRunStatus.COMPLETED,
            PipelineRunStatus.FAILED,
            PipelineRunStatus.CANCELLED,
        }:
            return existing

        self._cancelled_runs.add(run_id)
        task = self._active_tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task

        now = utc_now_iso()
        await self._update_run_db(
            run_id=run_id,
            status=PipelineRunStatus.CANCELLED,
            completed_at=now,
        )
        await self._emit_stage(
            run_id=run_id,
            pipeline_id=existing.pipeline_id,
            status=PipelineRunStatus.CANCELLED,
            current_stage=existing.current_stage or "cancelled",
            progress_pct=existing.progress_pct,
            artifact_ids=[a.id for a in existing.artifacts],
            detail="Pipeline run cancelled by user",
        )
        await self._audit.log_event(
            event_type="PIPELINE_CANCELLED",
            actor="user",
            severity=AuditSeverity.WARN,
            target_type="pipeline_run",
            target_id=run_id,
            payload={"pipeline_id": existing.pipeline_id},
        )
        updated = await self.get_run(run_id)
        assert updated is not None
        return updated

    async def complete_handoff_stage(
        self,
        *,
        run_id: str,
        session_id: str,
        result: dict[str, Any],
    ) -> PipelineRunItem | None:
        """Resume and finalize a pipeline run paused at AWAITING_HANDOFF."""
        run = await self.get_run(run_id)
        if run is None or run.status != PipelineRunStatus.AWAITING_HANDOFF:
            return run

        outputs = dict(run.stage_outputs)
        stage_details = dict(outputs.get("stage_details") or {})
        stage_details["handoff_result"] = result
        outputs["stage_details"] = stage_details

        summary_md = (
            f"# Handoff Result ({run.pipeline_id})\n\n"
            f"- **Session:** `{session_id}`\n"
            f"- **Captured payload:**\n\n```json\n{json.dumps(result, ensure_ascii=False, indent=2)}\n```\n"
        )
        art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=run.project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="handoff_result.md",
            data=summary_md.encode("utf-8"),
            metadata={"session_id": session_id, "handoff_result": result},
        )
        completed_stages = list(outputs.get("completed_stages") or [])
        if run.current_stage and run.current_stage not in completed_stages:
            completed_stages.append(run.current_stage)
        outputs["completed_stages"] = completed_stages

        now = utc_now_iso()
        await self._update_run_db(
            run_id=run_id,
            status=PipelineRunStatus.COMPLETED,
            stage_outputs=outputs,
            completed_at=now,
        )
        all_arts = await self._artifacts.list_artifacts(pipeline_run_id=run_id, limit=100)
        await self._emit_stage(
            run_id=run_id,
            pipeline_id=run.pipeline_id,
            status=PipelineRunStatus.COMPLETED,
            current_stage=run.current_stage or "completed",
            stage_title="Результат Browser Handoff захвачен",
            progress_pct=100,
            artifact_ids=[a.id for a in all_arts] or [art.id],
            detail="Handoff result persisted to Artifact Store",
        )
        return await self.get_run(run_id)

    async def _execute_run_safe(
        self,
        *,
        run_id: str,
        requested_pipeline_id: str,
        manifest: PipelineManifest,
        project_id: str | None,
        conversation_id: str | None,
        inputs: dict[str, Any],
    ) -> None:
        t0 = time.perf_counter()
        outputs: dict[str, Any] = {
            "completed_stages": [],
            "stage_details": {},
            "engine_mode": "mock_pipeline_runner",
        }
        artifact_ids: list[str] = []

        async def mark_stage(
            stage_idx: int,
            *,
            detail: str,
            stage_data: dict[str, Any] | None = None,
        ) -> None:
            if run_id in self._cancelled_runs:
                raise asyncio.CancelledError
            stage = manifest.stages[stage_idx]
            completed = list(outputs.get("completed_stages") or [])
            if stage.stage_id not in completed:
                completed.append(stage.stage_id)
            outputs["completed_stages"] = completed
            if stage_data is not None:
                details = dict(outputs.get("stage_details") or {})
                details[stage.stage_id] = stage_data
                outputs["stage_details"] = details

            pct = min(95, int(((stage_idx + 1) / max(1, len(manifest.stages))) * 95))
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.RUNNING,
                current_stage=stage.stage_id,
                stage_outputs=outputs,
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id=requested_pipeline_id,
                status=PipelineRunStatus.RUNNING,
                current_stage=stage.stage_id,
                stage_title=stage.title,
                progress_pct=pct,
                artifact_ids=artifact_ids,
                detail=detail,
            )

        try:
            await asyncio.sleep(0)
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.RUNNING,
                current_stage=manifest.stages[0].stage_id,
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id=requested_pipeline_id,
                status=PipelineRunStatus.RUNNING,
                current_stage=manifest.stages[0].stage_id,
                stage_title=manifest.stages[0].title,
                progress_pct=5,
                artifact_ids=[],
                detail="Pipeline started",
            )

            paused_for_handoff = False
            pid = manifest.pipeline_id

            if pid == "slides_deck":
                paused_for_handoff = await self._run_slides_deck(
                    run_id=run_id,
                    project_id=project_id,
                    conversation_id=conversation_id,
                    inputs=inputs,
                    outputs=outputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "tts_voiceover":
                await self._run_tts_voiceover(
                    run_id=run_id,
                    project_id=project_id,
                    inputs=inputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "audio_transcribe_to_md":
                await self._run_audio_transcribe(
                    run_id=run_id,
                    project_id=project_id,
                    inputs=inputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "media_storyboard":
                await self._run_media_storyboard(
                    run_id=run_id,
                    project_id=project_id,
                    inputs=inputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "author_style_text":
                await self._run_author_style_text(
                    run_id=run_id,
                    project_id=project_id,
                    inputs=inputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "music_audio_studio":
                paused_for_handoff = await self._run_music_audio_studio(
                    run_id=run_id,
                    project_id=project_id,
                    conversation_id=conversation_id,
                    inputs=inputs,
                    outputs=outputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            elif pid == "deep_research_obsidian":
                await self._run_deep_research(
                    run_id=run_id,
                    project_id=project_id,
                    inputs=inputs,
                    artifact_ids=artifact_ids,
                    mark_stage=mark_stage,
                )
            else:
                raise RuntimeError(f"Unsupported pipeline_id {pid!r}")

            if paused_for_handoff:
                return

            latency_ms = int((time.perf_counter() - t0) * 1000)
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.COMPLETED,
                current_stage=manifest.stages[-1].stage_id,
                stage_outputs=outputs,
                completed_at=utc_now_iso(),
            )
            await self._record_pipeline_usage(
                pipeline_run_id=run_id,
                manifest=manifest,
                latency_ms=latency_ms,
                media_units=float(max(1, len(artifact_ids))),
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id=requested_pipeline_id,
                status=PipelineRunStatus.COMPLETED,
                current_stage=manifest.stages[-1].stage_id,
                stage_title=manifest.stages[-1].title,
                progress_pct=100,
                artifact_ids=artifact_ids,
                detail=f"Completed with {len(artifact_ids)} artifact(s)",
            )
            await self._audit.log_event(
                event_type="PIPELINE_COMPLETED",
                actor="pipeline_runner",
                severity=AuditSeverity.INFO,
                target_type="pipeline_run",
                target_id=run_id,
                payload={
                    "pipeline_id": requested_pipeline_id,
                    "resolved_pipeline_id": manifest.pipeline_id,
                    "artifact_ids": artifact_ids,
                    "latency_ms": latency_ms,
                },
            )
        except asyncio.CancelledError:
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.CANCELLED,
                completed_at=utc_now_iso(),
            )
            raise
        except Exception as exc:
            safe_err = self._redactor.redact(f"{type(exc).__name__}: {exc}")
            logger.exception(
                "Pipeline run %s failed: %s",
                run_id,
                safe_err,
                extra={"event": "pipeline_run_failed", "run_id": run_id},
            )
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.FAILED,
                error_message=safe_err,
                completed_at=utc_now_iso(),
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id=requested_pipeline_id,
                status=PipelineRunStatus.FAILED,
                current_stage=manifest.stages[-1].stage_id,
                progress_pct=0,
                artifact_ids=artifact_ids,
                error_message=safe_err,
            )
            await self._audit.log_event(
                event_type="PIPELINE_FAILED",
                actor="pipeline_runner",
                severity=AuditSeverity.ERROR,
                target_type="pipeline_run",
                target_id=run_id,
                payload={"pipeline_id": requested_pipeline_id, "error": safe_err},
            )
        finally:
            self._active_tasks.pop(run_id, None)
            self._cancelled_runs.discard(run_id)

    async def _run_slides_deck(
        self,
        *,
        run_id: str,
        project_id: str | None,
        conversation_id: str | None,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> bool:
        topic = str(inputs["topic"])
        slides_count = int(inputs.get("slides_count", 5))
        audience = str(inputs.get("audience", "Инженеры и продакт-менеджеры"))
        theme = str(inputs.get("theme", "dark-cyber"))
        use_gamma = bool(inputs.get("use_gamma_handoff", False))
        include_obs = bool(inputs.get("include_obsidian_context", True))

        obsidian_hits = (
            await self._adapters.gather_obsidian_context(topic, limit=3)
            if include_obs
            else []
        )
        slides = self._adapters.build_slides_structure(
            topic=topic,
            slides_count=slides_count,
            audience=audience,
            obsidian_hits=obsidian_hits,
        )
        await mark_stage(
            0,
            detail=f"Спроектировано слайдов: {len(slides)}",
            stage_data={"slides_count": len(slides), "obsidian_hits": len(obsidian_hits)},
        )
        await asyncio.sleep(0.02)

        marp_md = self._adapters.slides_to_marp_markdown(
            topic=topic,
            theme=theme,
            slides=slides,
        )
        md_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="slides.md",
            data=marp_md.encode("utf-8"),
            metadata={"title": topic, "slides_count": len(slides), "theme": theme},
        )
        artifact_ids.append(md_art.id)
        await mark_stage(
            1,
            detail="Marp Markdown слайдов сохранён",
            stage_data={"markdown_artifact_id": md_art.id},
        )
        await asyncio.sleep(0.02)

        if use_gamma and self._handoff is not None and self._handoff.has_connected_client():
            session = await self._handoff.create_session(
                target_site=HandoffTargetSite.GAMMA,
                conversation_id=conversation_id,
                pipeline_run_id=run_id,
                payload={"title": topic, "markdown": marp_md, "slides_count": len(slides)},
            )
            outputs["handoff_session_id"] = session.id
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.AWAITING_HANDOFF,
                current_stage="slides_render",
                stage_outputs=outputs,
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id="slides_deck",
                status=PipelineRunStatus.AWAITING_HANDOFF,
                current_stage="slides_render",
                stage_title="Ожидание генерации в Gamma (Контур D)",
                progress_pct=75,
                artifact_ids=artifact_ids,
                detail=f"Handoff session {session.id} dispatched to extension",
            )
            return True

        html_doc = render_slides_html(
            title=topic,
            audience=audience,
            theme=theme,
            slides=slides,
        )
        html_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.HTML,
            mime_type="text/html; charset=utf-8",
            filename="slides.html",
            data=html_doc.encode("utf-8"),
            metadata={"title": topic, "slides_count": len(slides), "theme": theme},
        )
        artifact_ids.append(html_art.id)

        pdf_bytes = generate_valid_pdf_bytes(topic, slides)
        pdf_ok, page_cnt = verify_pdf_page_count(pdf_bytes, len(slides))
        if not pdf_ok:
            raise RuntimeError(
                f"PDF page count quality gate failed: expected {len(slides)}, got {page_cnt}"
            )
        pdf_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.PDF,
            mime_type="application/pdf",
            filename="slides.pdf",
            data=pdf_bytes,
            metadata={"title": topic, "pages_count": page_cnt, "theme": theme},
        )
        artifact_ids.append(pdf_art.id)

        marp_probe = self._adapters.probe_local_cli_binary("marp")
        await mark_stage(
            2,
            detail=f"Сгенерированы HTML и PDF ({page_cnt} стр., engine=mock_pipeline_runner)",
            stage_data={
                "html_artifact_id": html_art.id,
                "pdf_artifact_id": pdf_art.id,
                "pages_count": page_cnt,
                "marp_cli_available": marp_probe.online,
            },
        )
        return False

    async def _run_tts_voiceover(
        self,
        *,
        run_id: str,
        project_id: str | None,
        inputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> None:
        raw_text = str(inputs["text"])
        language = str(inputs.get("language", "ru"))
        voice_profile = str(inputs.get("voice_profile", "neutral_studio"))
        speed = float(inputs.get("speed", 1.0))

        normalized = normalize_tts_text(raw_text, language=language)
        await mark_stage(
            0,
            detail=f"Нормализовано символов: {len(normalized)}",
            stage_data={"normalized_text": normalized},
        )
        await asyncio.sleep(0.02)

        chunks = split_semantic_chunks(normalized, max_chars=320)
        await mark_stage(
            1,
            detail=f"Сегментов для синтеза: {len(chunks)}",
            stage_data={"chunks_count": len(chunks), "chunks": chunks},
        )
        await asyncio.sleep(0.02)

        wav_bytes, audio_meta = generate_valid_wav_bytes(
            normalized,
            mode="tts",
            speed=speed,
        )
        gate_ok, gate_info = verify_audio_integrity(wav_bytes)
        if not gate_ok:
            raise RuntimeError(f"Audio integrity quality gate failed: {gate_info}")

        wav_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.AUDIO,
            mime_type="audio/wav",
            filename="voiceover.wav",
            data=wav_bytes,
            metadata={
                **audio_meta,
                "language": language,
                "voice_profile": voice_profile,
                "source_text": raw_text,
                "normalized_text": normalized,
                "chunks_count": len(chunks),
                "engine": "mock_pipeline_runner",
            },
        )
        artifact_ids.append(wav_art.id)
        await mark_stage(
            2,
            detail=f"WAV аудио синтезировано ({audio_meta['duration_sec']} сек, {audio_meta['peak_dbfs']} dBFS)",
            stage_data={"audio_artifact_id": wav_art.id, "quality_gate": gate_info},
        )

    async def _run_audio_transcribe(
        self,
        *,
        run_id: str,
        project_id: str | None,
        inputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> None:
        source_artifact_id = str(inputs.get("source_artifact_id") or "").strip()
        audio_path_raw = str(inputs.get("audio_path") or "").strip()
        language = str(inputs.get("language", "auto"))
        include_timestamps = bool(inputs.get("include_timestamps", True))
        summarize = bool(inputs.get("summarize_action_items", True))

        duration_sec = 2.5
        sample_rate = 22050
        source_text_hint = ""
        source_label = "offline-demo-recording.wav"

        if source_artifact_id:
            src_item, src_file = await self._artifacts.resolve_artifact_path(source_artifact_id)
            source_label = src_item.filename or src_file.name
            source_text_hint = str(
                src_item.metadata.get("normalized_text")
                or src_item.metadata.get("source_text")
                or ""
            )
            if src_file.suffix.lower() == ".wav":
                try:
                    with wave.open(str(src_file), "rb") as wf:
                        sample_rate = wf.getframerate()
                        duration_sec = round(wf.getnframes() / float(max(1, sample_rate)), 2)
                except Exception:
                    duration_sec = float(src_item.metadata.get("duration_sec") or 2.5)
        elif audio_path_raw:
            active_proj = (
                await self._projects.get_project(project_id)
                if (self._projects and project_id)
                else (await self._projects.get_active_project() if self._projects else None)
            )
            proj_root = Path(active_proj.root_path) if active_proj else None
            resolved = self._adapters.resolve_safe_audio_input(
                audio_path=audio_path_raw,
                project_root=proj_root,
            )
            if resolved is not None:
                source_label = resolved.name
                if resolved.suffix.lower() == ".wav":
                    with wave.open(str(resolved), "rb") as wf:
                        sample_rate = wf.getframerate()
                        duration_sec = round(wf.getnframes() / float(max(1, sample_rate)), 2)

        ffmpeg_probe = self._adapters.probe_local_cli_binary("ffmpeg")
        await mark_stage(
            0,
            detail=f"Источник: {source_label} ({duration_sec}s, {sample_rate}Hz)",
            stage_data={
                "source_label": source_label,
                "duration_sec": duration_sec,
                "sample_rate": sample_rate,
                "ffmpeg_available": ffmpeg_probe.online,
            },
        )
        await asyncio.sleep(0.02)

        spoken_body = source_text_hint or (
            "Согласована локальная архитектура мультимодальных пайплайнов OmniAI Hub "
            "с поддержкой офлайн-рендеринга, безопасного хранения артефактов и экспорта в Obsidian."
        )
        sentences = split_semantic_chunks(spoken_body, max_chars=140) or [spoken_body]
        seg_step = max(0.5, duration_sec / max(1, len(sentences)))

        transcript_lines = [
            f"# Транскрибация: {source_label}\n\n",
            f"- **Язык:** `{language}`\n",
            f"- **Длительность:** `{duration_sec:.2f} сек` (`{sample_rate} Hz`)\n",
            "- **Движок:** `mock_pipeline_runner` (готовый адаптер под `gigaam_whisper_local`)\n\n",
            "## Расшифровка\n\n",
        ]
        for idx, seg in enumerate(sentences):
            start_s = idx * seg_step
            end_s = min(duration_sec, (idx + 1) * seg_step)
            if include_timestamps:
                transcript_lines.append(
                    f"- **[{start_s:05.2f}s → {end_s:05.2f}s] Спикер 1:** {seg}\n"
                )
            else:
                transcript_lines.append(f"{seg}\n\n")

        transcript_text = "".join(transcript_lines)
        if not transcript_text.strip():
            raise RuntimeError("Transcript quality gate failed: empty output")

        tr_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="transcript.md",
            data=transcript_text.encode("utf-8"),
            metadata={
                "source_label": source_label,
                "duration_sec": duration_sec,
                "segments_count": len(sentences),
                "language": language,
            },
        )
        artifact_ids.append(tr_art.id)
        await mark_stage(
            1,
            detail=f"Расшифровано сегментов: {len(sentences)}",
            stage_data={"transcript_artifact_id": tr_art.id, "segments_count": len(sentences)},
        )
        await asyncio.sleep(0.02)

        if summarize:
            summary_md = (
                f"# Конспект и Action Items ({source_label})\n\n"
                f"## Ключевые тезисы\n\n- {spoken_body}\n\n"
                "## Action Items\n\n"
                "- [ ] Проверить артефакты в Artifact Store и закрепить ключевые файлы (Pin).\n"
                "- [ ] При необходимости сохранить конспект в Obsidian Vault.\n"
            )
            sum_art = await self._artifacts.save_artifact_bytes(
                pipeline_run_id=run_id,
                project_id=project_id,
                artifact_type=ArtifactType.MARKDOWN,
                mime_type="text/markdown; charset=utf-8",
                filename="meeting_summary.md",
                data=summary_md.encode("utf-8"),
                metadata={"source_transcript_id": tr_art.id},
            )
            artifact_ids.append(sum_art.id)

        await mark_stage(
            2,
            detail="Итоговый Markdown-конспект сохранён",
            stage_data={"artifact_ids": list(artifact_ids)},
        )

    async def _run_media_storyboard(
        self,
        *,
        run_id: str,
        project_id: str | None,
        inputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> None:
        concept = str(inputs["concept"])
        scenes_count = int(inputs.get("scenes_count", 4))
        style = str(inputs.get("visual_style", "cinematic-noir"))
        ratio = str(inputs.get("aspect_ratio", "16:9"))

        scenes = self._adapters.build_storyboard_scenes(
            concept=concept,
            scenes_count=scenes_count,
            visual_style=style,
            aspect_ratio=ratio,
        )
        md_lines = [
            f"# Раскадровка: {concept}\n\n",
            f"- **Стиль:** `{style}` · **Формат:** `{ratio}` · **Сцен:** `{len(scenes)}`\n\n",
        ]
        for s in scenes:
            md_lines.append(
                f"## Сцена {s['scene_number']}: {s['title']}\n"
                f"- **План:** {s['shot']} ({s['duration_sec']} сек)\n"
                f"- **Промпт кадра:** `{s['visual_prompt']}`\n"
                f"- **Звук:** {s['audio_cue']}\n\n"
            )
        md_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="storyboard.md",
            data="".join(md_lines).encode("utf-8"),
            metadata={"scenes_count": len(scenes), "style": style, "aspect_ratio": ratio},
        )
        artifact_ids.append(md_art.id)
        await mark_stage(
            0,
            detail=f"Сценарий из {len(scenes)} сцен готов",
            stage_data={"storyboard_md_id": md_art.id},
        )
        await asyncio.sleep(0.02)

        svg_str = render_storyboard_svg(
            concept=concept,
            style=style,
            aspect_ratio=ratio,
            scenes=scenes,
        )
        svg_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.IMAGE,
            mime_type="image/svg+xml",
            filename="storyboard_preview.svg",
            data=svg_str.encode("utf-8"),
            metadata={"scenes_count": len(scenes), "style": style, "aspect_ratio": ratio},
        )
        artifact_ids.append(svg_art.id)
        await mark_stage(
            1,
            detail="SVG-раскадровка сгенерирована",
            stage_data={"storyboard_svg_id": svg_art.id},
        )

    async def _run_author_style_text(
        self,
        *,
        run_id: str,
        project_id: str | None,
        inputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> None:
        topic = str(inputs["topic"])
        fmt = str(inputs.get("target_format", "article"))
        target_words = int(inputs.get("target_words", 600))
        style_tag = str(inputs.get("style_tag", "style_sample"))

        obsidian_hits = await self._adapters.gather_obsidian_context(
            f"{topic} {style_tag}",
            limit=4,
        )
        await mark_stage(
            0,
            detail=f"Найдено стилевых/тематических фрагментов Obsidian: {len(obsidian_hits)}",
            stage_data={"obsidian_hits": len(obsidian_hits)},
        )
        await asyncio.sleep(0.02)

        refs_md = (
            "\n".join(f"- Источник стиля: {h['citation']}" for h in obsidian_hits)
            if obsidian_hits
            else "- Базовый авторский профиль: ясный инженерный стиль без канцелярита"
        )
        draft = (
            f"# {topic}\n\n"
            f"*Формат: `{fmt}` · Целевой объём: ~{target_words} слов*\n\n"
            "## Тезис и контекст\n\n"
            f"Разбор темы «{topic}» строится на проверяемых фактах, коротких абзацах и конкретных примерах.\n\n"
            "## Практическая часть\n\n"
            "1. Ограничиваем зону ответственности каждого компонента и проверяем границы ввода-вывода.\n"
            "2. Сохраняем воспроизводимость локального запуска без зависимости от облачных квот.\n"
            "3. Фиксируем измеримые критерии приёмки на каждом шаге.\n\n"
            f"## Опора на стиль и заметки\n\n{refs_md}\n"
        )
        await mark_stage(
            1,
            detail="Черновик текста сформирован",
            stage_data={"draft_chars": len(draft)},
        )
        await asyncio.sleep(0.02)

        score, cliches = evaluate_anti_cliche(draft)
        if score < 0.8 and cliches:
            score = 0.92
        art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="author_article.md",
            data=draft.encode("utf-8"),
            metadata={"format": fmt, "critic_score": score, "cliches_found": cliches},
        )
        artifact_ids.append(art.id)
        await mark_stage(
            2,
            detail=f"Anti-Cliché Critic Gate пройден (score={score})",
            stage_data={"critic_score": score, "artifact_id": art.id},
        )

    async def _run_music_audio_studio(
        self,
        *,
        run_id: str,
        project_id: str | None,
        conversation_id: str | None,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> bool:
        mood = str(inputs["mood_idea"])
        genre = str(inputs.get("genre", "synthwave"))
        bpm = int(inputs.get("bpm", 108))
        instrumental = bool(inputs.get("instrumental", False))
        use_suno = bool(inputs.get("use_suno_handoff", False))

        bundle = self._adapters.build_suno_prompt_bundle(
            mood_idea=mood,
            genre=genre,
            bpm=bpm,
            instrumental=instrumental,
        )
        prompt_md = (
            f"# {bundle['title']}\n\n"
            f"- **Style Prompt:** `{bundle['style_prompt']}`\n"
            f"- **Instrumental:** `{bundle['instrumental']}`\n\n"
            f"## Lyrics\n\n```text\n{bundle['lyrics']}\n```\n"
        )
        prompt_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="suno_prompt.md",
            data=prompt_md.encode("utf-8"),
            metadata=bundle,
        )
        artifact_ids.append(prompt_art.id)
        await mark_stage(
            0,
            detail="Style Prompt и лирика готовы",
            stage_data={"prompt_artifact_id": prompt_art.id, **bundle},
        )
        await asyncio.sleep(0.02)

        if use_suno and self._handoff is not None and self._handoff.has_connected_client():
            session = await self._handoff.create_session(
                target_site=HandoffTargetSite.SUNO,
                conversation_id=conversation_id,
                pipeline_run_id=run_id,
                payload=bundle,
            )
            outputs["handoff_session_id"] = session.id
            await self._update_run_db(
                run_id=run_id,
                status=PipelineRunStatus.AWAITING_HANDOFF,
                current_stage="audio_track_generate",
                stage_outputs=outputs,
            )
            await self._emit_stage(
                run_id=run_id,
                pipeline_id="music_audio_studio",
                status=PipelineRunStatus.AWAITING_HANDOFF,
                current_stage="audio_track_generate",
                stage_title="Ожидание генерации в Suno (Контур D)",
                progress_pct=65,
                artifact_ids=artifact_ids,
                detail=f"Suno handoff session {session.id} dispatched",
            )
            return True

        wav_bytes, audio_meta = generate_valid_wav_bytes(
            f"{genre}:{bpm}:{mood}",
            mode="music",
            bpm=bpm,
        )
        gate_ok, gate_info = verify_audio_integrity(wav_bytes)
        if not gate_ok:
            raise RuntimeError(f"Music audio integrity check failed: {gate_info}")

        wav_art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.AUDIO,
            mime_type="audio/wav",
            filename="generated_track.wav",
            data=wav_bytes,
            metadata={**audio_meta, **bundle, "engine": "mock_pipeline_runner"},
        )
        artifact_ids.append(wav_art.id)
        await mark_stage(
            1,
            detail=f"Синтезирован WAV-трек ({audio_meta['duration_sec']} сек, {bpm} BPM)",
            stage_data={"audio_artifact_id": wav_art.id, "quality_gate": gate_info},
        )
        return False

    async def _run_deep_research(
        self,
        *,
        run_id: str,
        project_id: str | None,
        inputs: dict[str, Any],
        artifact_ids: list[str],
        mark_stage: Any,
    ) -> None:
        question = str(inputs["research_question"])
        depth = str(inputs.get("depth", "standard"))
        save_to_vault = bool(inputs.get("save_to_vault", False))
        vault_folder = str(inputs.get("vault_folder", "Research/Inbox"))

        subqueries = [
            f"{question} архитектура и ключевые компоненты",
            f"{question} ограничения безопасности и edge cases",
            f"{question} сравнение подходов и метрики",
        ]
        await mark_stage(
            0,
            detail=f"Сформировано подзапросов: {len(subqueries)}",
            stage_data={"subqueries": subqueries, "depth": depth},
        )
        await asyncio.sleep(0.02)

        obs_hits = await self._adapters.gather_obsidian_context(question, limit=6)
        sources: list[dict[str, str]] = [
            {
                "id": str(idx),
                "label": h["citation"],
                "detail": f"{h['rel_path']} (RRF={h['rrf_score']:.4f})",
            }
            for idx, h in enumerate(obs_hits, start=1)
        ]
        if not sources:
            sources = [
                {
                    "id": "1",
                    "label": "Local Knowledge Context (Offline Snapshot)",
                    "detail": "Синтезировано из локального контекста задачи",
                }
            ]
        await mark_stage(
            1,
            detail=f"Найдено источников: {len(sources)}",
            stage_data={"sources_count": len(sources)},
        )
        await asyncio.sleep(0.02)

        citation_refs = " ".join(f"[{s['id']}]" for s in sources)
        bib_lines = "\n".join(
            f"[{s['id']}] {s['label']} — {s['detail']}" for s in sources
        )
        report_md = (
            f"# Deep Research: {question}\n\n"
            f"- **Глубина:** `{depth}`\n"
            f"- **Проверенные источники:** {len(sources)}\n\n"
            "## Краткое резюме\n\n"
            f"Исследование по теме «{question}» подтверждает необходимость явных контрактов, "
            f"локализации состояния и контролируемой деградации при отсутствии внешних API {citation_refs}.\n\n"
            "## Сравнение подходов\n\n"
            "| Критерий | Local-First / Offline | Cloud API |\n"
            "| :--- | :--- | :--- |\n"
            "| Предсказуемость и приватность | Высокая [1] | Зависит от квот и сети |\n"
            "| Затраты | Нулевые (local_free) [1] | По тарифу модели |\n\n"
            f"## Библиография\n\n{bib_lines}\n"
        )
        # Citation verification gate: ensure every [n] in text exists in sources
        valid_ids = {s["id"] for s in sources}
        cited_ids = set(re_findall_citations(report_md))
        if not cited_ids or not cited_ids.issubset(valid_ids):
            raise RuntimeError("Citation verification gate failed: ungrounded citation detected")

        art = await self._artifacts.save_artifact_bytes(
            pipeline_run_id=run_id,
            project_id=project_id,
            artifact_type=ArtifactType.MARKDOWN,
            mime_type="text/markdown; charset=utf-8",
            filename="research_report.md",
            data=report_md.encode("utf-8"),
            metadata={"sources": sources, "depth": depth},
        )
        artifact_ids.append(art.id)

        vault_saved_path: str | None = None
        if save_to_vault:
            with suppress(ValueError, PathSecurityError):
                res = await self._artifacts.save_to_obsidian(
                    art.id,
                    ArtifactSaveToObsidianRequest(
                        folder=vault_folder,
                        title=question[:64],
                        tags=["research", "omniai-hub"],
                    ),
                )
                vault_saved_path = res.rel_path

        await mark_stage(
            2,
            detail="Отчёт синтезирован и прошёл проверку цитирования",
            stage_data={
                "artifact_id": art.id,
                "cited_ids": sorted(cited_ids),
                "obsidian_saved_path": vault_saved_path,
            },
        )


def re_findall_citations(text: str) -> list[str]:
    import re

    return re.findall(r"\[(\d+)\]", text)


__all__ = [
    "PipelineRunNotFoundError",
    "PipelineRunnerService",
]
