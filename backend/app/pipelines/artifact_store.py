"""SafePathResolver-guarded Artifact Store and Obsidian Vault exporter."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    ArtifactItem,
    ArtifactSaveToObsidianRequest,
    ArtifactSaveToObsidianResponse,
    ArtifactType,
    AuditSeverity,
    utc_now_iso,
)
from app.core.security import SafePathResolver
from app.memory.obsidian_indexer import ObsidianIndexerService

_SAFE_SEGMENT_RE = re.compile(r"[^0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_.\-]+")
_DEFAULT_TTL_DAYS = 30


def sanitize_filename(raw_name: str, *, fallback_ext: str = ".bin") -> str:
    """Normalize a single filename component safely before SafePathResolver validation."""
    base = raw_name.strip().replace("\\", "/").split("/")[-1]
    cleaned = _SAFE_SEGMENT_RE.sub("_", base).strip("._ ")
    if not cleaned:
        cleaned = f"artifact{fallback_ext}"
    return cleaned[:120]


def _slugify_title(raw: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_\-]+", "-", raw.strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    return (cleaned or "artifact-note")[:80]


class ArtifactStoreService:
    """Manages pipeline output files inside OMNIAI_ARTIFACTS_DIR and SQLite pipeline_artifacts."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        artifacts_dir: Path,
        protected_paths: list[str] | None = None,
        obsidian_indexer: ObsidianIndexerService | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._artifacts_dir = artifacts_dir.resolve(strict=False)
        self._artifacts_dir.mkdir(parents=True, exist_ok=True)
        self._protected_paths = protected_paths or []
        self._resolver = SafePathResolver(
            base_dir=self._artifacts_dir,
            protected_paths=self._protected_paths or (),
        )
        self._obsidian = obsidian_indexer

    @property
    def artifacts_dir(self) -> Path:
        return self._artifacts_dir

    @property
    def resolver(self) -> SafePathResolver:
        return self._resolver

    @staticmethod
    def _row_to_item(row: Any) -> ArtifactItem:
        raw_path = str(row["file_path"])
        return ArtifactItem(
            id=str(row["id"]),
            pipeline_run_id=row["pipeline_run_id"],
            project_id=row["project_id"],
            filename=Path(raw_path).name,
            artifact_type=ArtifactType(str(row["artifact_type"])),
            mime_type=str(row["mime_type"]),
            file_path=raw_path,
            size_bytes=int(row["size_bytes"]),
            sha256=str(row["sha256"]),
            pinned=bool(row["pinned"]),
            metadata=json.loads(str(row["metadata_json"] or "{}")),
            expires_at=row["expires_at"],
            created_at=str(row["created_at"]),
        )

    async def save_artifact_bytes(
        self,
        *,
        pipeline_run_id: str,
        project_id: str | None,
        artifact_type: ArtifactType,
        mime_type: str,
        filename: str,
        data: bytes,
        metadata: dict[str, Any] | None = None,
        pinned: bool = False,
    ) -> ArtifactItem:
        """Persist bytes safely under artifacts/<YYYY-MM>/<run_id>/<filename> and index in SQLite."""
        month_dir = datetime.now(tz=UTC).strftime("%Y-%m")
        safe_run_seg = sanitize_filename(pipeline_run_id, fallback_ext="")
        safe_name = sanitize_filename(filename)
        rel_path = f"{month_dir}/{safe_run_seg}/{safe_name}"

        target_path = self._resolver.resolve(rel_path)
        if target_path.exists():
            stem = target_path.stem
            suffix = target_path.suffix
            rel_path = f"{month_dir}/{safe_run_seg}/{stem}_{uuid4().hex[:6]}{suffix}"
            target_path = self._resolver.resolve(rel_path)

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(data)

        sha256 = hashlib.sha256(data).hexdigest()
        size_bytes = len(data)
        artifact_id = uuid4().hex
        now_dt = datetime.now(tz=UTC)
        created_at = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        expires_at = (
            None
            if pinned
            else (now_dt + timedelta(days=_DEFAULT_TTL_DAYS))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        meta_obj = dict(metadata or {})
        meta_obj.setdefault("filename", target_path.name)

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO pipeline_artifacts (
                    id, pipeline_run_id, project_id, artifact_type, mime_type,
                    file_path, size_bytes, sha256, pinned, metadata_json, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    artifact_id,
                    pipeline_run_id,
                    project_id,
                    artifact_type.value,
                    mime_type,
                    rel_path,
                    size_bytes,
                    sha256,
                    1 if pinned else 0,
                    json.dumps(meta_obj, ensure_ascii=False),
                    expires_at,
                    created_at,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        return ArtifactItem(
            id=artifact_id,
            pipeline_run_id=pipeline_run_id,
            project_id=project_id,
            filename=target_path.name,
            artifact_type=artifact_type,
            mime_type=mime_type,
            file_path=rel_path,
            size_bytes=size_bytes,
            sha256=sha256,
            pinned=pinned,
            metadata=meta_obj,
            expires_at=expires_at,
            created_at=created_at,
        )

    async def list_artifacts(
        self,
        *,
        pipeline_run_id: str | None = None,
        artifact_type: ArtifactType | None = None,
        pinned: bool | None = None,
        limit: int = 100,
    ) -> list[ArtifactItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if pipeline_run_id:
            clauses.append("pipeline_run_id = ?")
            params.append(pipeline_run_id)
        if artifact_type is not None:
            clauses.append("artifact_type = ?")
            params.append(artifact_type.value)
        if pinned is not None:
            clauses.append("pinned = ?")
            params.append(1 if pinned else 0)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        sql = f"SELECT * FROM pipeline_artifacts {where_sql} ORDER BY created_at DESC, rowid DESC LIMIT ?;"

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(sql, tuple(params))
            rows = list(await cur.fetchall())
            await cur.close()
            return [self._row_to_item(r) for r in rows]
        finally:
            await conn.close()

    async def get_artifact(self, artifact_id: str) -> ArtifactItem | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM pipeline_artifacts WHERE id = ?;",
                (artifact_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            return self._row_to_item(row) if row is not None else None
        finally:
            await conn.close()

    async def set_pinned(self, artifact_id: str, pinned: bool) -> ArtifactItem | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM pipeline_artifacts WHERE id = ?;",
                (artifact_id,),
            )
            existing = await cur.fetchone()
            await cur.close()
            if existing is None:
                return None

            new_expires = (
                None
                if pinned
                else (datetime.now(tz=UTC) + timedelta(days=_DEFAULT_TTL_DAYS))
                .isoformat(timespec="milliseconds")
                .replace("+00:00", "Z")
            )
            await conn.execute(
                "UPDATE pipeline_artifacts SET pinned = ?, expires_at = ? WHERE id = ?;",
                (1 if pinned else 0, new_expires, artifact_id),
            )
            await conn.commit()

            cur2 = await conn.execute(
                "SELECT * FROM pipeline_artifacts WHERE id = ?;",
                (artifact_id,),
            )
            updated = await cur2.fetchone()
            await cur2.close()
            return self._row_to_item(updated) if updated is not None else None
        finally:
            await conn.close()

    async def resolve_artifact_path(self, artifact_id: str) -> tuple[ArtifactItem, Path]:
        item = await self.get_artifact(artifact_id)
        if item is None:
            raise FileNotFoundError(f"Artifact {artifact_id!r} not found")
        safe_path = self._resolver.resolve(item.file_path, must_exist=True)
        if not safe_path.is_file():
            raise FileNotFoundError(f"Artifact file missing on disk: {item.file_path}")
        return item, safe_path

    async def save_to_obsidian(
        self,
        artifact_id: str,
        req: ArtifactSaveToObsidianRequest | None = None,
    ) -> ArtifactSaveToObsidianResponse:
        if self._obsidian is None or self._obsidian.vault_path is None:
            raise ValueError("Obsidian Vault is not configured.")

        item, safe_path = await self.resolve_artifact_path(artifact_id)
        if item.artifact_type not in {
            ArtifactType.MARKDOWN,
            ArtifactType.JSON,
            ArtifactType.HTML,
        }:
            raise ValueError(
                f"Artifact type {item.artifact_type.value!r} cannot be exported directly as Markdown note."
            )

        raw_content = safe_path.read_text(encoding="utf-8", errors="replace")
        params = req or ArtifactSaveToObsidianRequest()
        vault_resolver = SafePathResolver(
            base_dir=self._obsidian.vault_path,
            protected_paths=self._protected_paths or (),
        )

        if params.rel_path:
            target_rel = params.rel_path.replace("\\", "/").lstrip("/")
            if not target_rel.lower().endswith(".md"):
                target_rel = f"{target_rel}.md"
        else:
            folder_clean = params.folder.replace("\\", "/").strip("/") or "Inbox/Artifacts"
            slug = _slugify_title(params.title or item.filename or f"artifact-{item.id[:8]}")
            if not slug.lower().endswith(".md"):
                slug = f"{slug}.md"
            target_rel = f"{folder_clean}/{slug}"

        dest_path = vault_resolver.resolve(target_rel)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        body = raw_content
        if not raw_content.lstrip().startswith("---"):
            tags_yaml = json.dumps(
                params.tags or ["omniai-hub", "pipeline-artifact"],
                ensure_ascii=False,
            )
            title_val = params.title or item.filename or item.id
            body = (
                f"---\n"
                f"title: {json.dumps(title_val, ensure_ascii=False)}\n"
                f"type: pipeline_artifact\n"
                f"artifact_id: {item.id}\n"
                f"pipeline_run_id: {item.pipeline_run_id or ''}\n"
                f"tags: {tags_yaml}\n"
                f"created: {utc_now_iso()}\n"
                f"---\n\n"
                f"{raw_content}"
            )

        dest_path.write_text(body, encoding="utf-8")
        rel_posix = dest_path.relative_to(self._obsidian.vault_path).as_posix()
        await self._obsidian.reindex_all(full=False)

        await self._audit.log_event(
            event_type="OBSIDIAN_NOTE_WRITTEN",
            actor="pipeline_artifact_store",
            severity=AuditSeverity.INFO,
            target_type="obsidian_note",
            target_id=rel_posix,
            payload={"artifact_id": item.id, "pipeline_run_id": item.pipeline_run_id},
        )
        return ArtifactSaveToObsidianResponse(
            artifact_id=item.id,
            rel_path=rel_posix,
            indexed=True,
        )
