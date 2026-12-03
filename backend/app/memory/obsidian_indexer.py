"""Obsidian Vault indexer and Windows 11 watchdog watcher with 750ms per-path debounce."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core.config import AppSettings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    ObsidianEmbeddingMode,
    ObsidianReindexResponse,
    ObsidianStatus,
    ObsidianSyncStatus,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import PathSecurityError, SafePathResolver
from app.memory.embeddings import (
    EMBEDDING_DIM,
    EmbeddingProvider,
    create_embedding_provider,
)
from app.memory.obsidian_parser import parse_obsidian_markdown

logger = logging.getLogger("omniai.memory.obsidian")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]

IGNORED_DIR_NAMES = frozenset({".git", ".obsidian", ".trash", "node_modules", "__pycache__"})


def _serialize_float32(vec: list[float]) -> bytes:
    import sqlite_vec

    return bytes(sqlite_vec.serialize_float32(vec))


def _is_ignored_rel_path(rel_path: str) -> bool:
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    if not parts:
        return True
    if any(part in IGNORED_DIR_NAMES for part in parts[:-1]):
        return True
    filename = parts[-1]
    if filename.startswith(".") or filename.endswith(".tmp"):
        return True
    return Path(filename).suffix.lower() != ".md"


class _ObsidianWatchHandler(FileSystemEventHandler):
    """Bridges watchdog OS thread events onto asyncio loop with per-path debounce."""

    def __init__(self, indexer: ObsidianIndexerService, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__()
        self._indexer = indexer
        self._loop = loop

    def _schedule(self, raw_path: str | bytes, *, deleted: bool = False) -> None:
        path_str = raw_path.decode("utf-8", errors="replace") if isinstance(raw_path, bytes) else raw_path
        with suppress(RuntimeError):
            self._loop.call_soon_threadsafe(
                self._indexer._enqueue_watch_event,
                path_str,
                deleted,
            )

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path, deleted=False)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path, deleted=False)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path, deleted=True)

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._schedule(event.src_path, deleted=True)
        dest_path = getattr(event, "dest_path", None)
        if dest_path:
            self._schedule(dest_path, deleted=False)


class ObsidianIndexerService:
    """Manages Obsidian Vault validation, incremental indexing, vec0 storage, and watchdog."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        settings: AppSettings,
        audit: AuditLogger,
        ws_emit: WsEmitCallback | None = None,
        debounce_sec: float = 0.75,
    ) -> None:
        self._db = db
        self._settings = settings
        self._audit = audit
        self._ws_emit = ws_emit
        self._debounce_sec = debounce_sec

        self._embedding_mode = ObsidianEmbeddingMode(settings.obsidian_embedding_mode)
        self._embedder: EmbeddingProvider = self._build_embedder(self._embedding_mode)

        self._sync_status: ObsidianSyncStatus = ObsidianSyncStatus.IDLE
        self._last_error: str | None = None
        self._last_indexed_at: str | None = None

        self._resolver: SafePathResolver | None = None
        self._vault_path: Path | None = None
        self._index_lock = asyncio.Lock()

        self._loop: asyncio.AbstractEventLoop | None = None
        self._observer: Any | None = None
        self._debounce_tasks: dict[str, asyncio.Task[None]] = {}

        if settings.obsidian_vault is not None:
            self._try_bind_vault(settings.obsidian_vault)

    @staticmethod
    def _build_embedder(mode: ObsidianEmbeddingMode) -> EmbeddingProvider:
        return create_embedding_provider(mode)

    def _try_bind_vault(self, raw_vault: Path) -> bool:
        try:
            resolver = SafePathResolver(base_dir=raw_vault)
            resolved = resolver.resolve(".", must_exist=True)
            if not resolved.is_dir():
                raise ValueError(f"Obsidian Vault path is not a directory: {resolved}")
            self._resolver = resolver
            self._vault_path = resolved
            self._last_error = None
            return True
        except Exception as exc:
            self._resolver = None
            self._vault_path = None
            self._last_error = str(exc)
            self._sync_status = ObsidianSyncStatus.ERROR
            logger.warning(
                "Obsidian Vault binding failed for %s: %s",
                raw_vault,
                exc,
                extra={"event": "obsidian_vault_bind_error"},
            )
            return False

    @property
    def vault_path(self) -> Path | None:
        return self._vault_path

    @property
    def resolver(self) -> SafePathResolver | None:
        return self._resolver

    @property
    def embedder(self) -> EmbeddingProvider:
        return self._embedder

    @property
    def embedding_mode(self) -> ObsidianEmbeddingMode:
        return self._embedding_mode

    @property
    def watcher_active(self) -> bool:
        return self._observer is not None and bool(self._observer.is_alive())

    async def _emit_progress(
        self,
        sync_status: ObsidianSyncStatus,
        indexed_notes: int,
        total_notes: int,
        last_note_path: str | None = None,
    ) -> None:
        self._sync_status = sync_status
        if self._ws_emit is None:
            return
        await self._ws_emit(
            WsDirection.SERVER_TO_CLIENT,
            WsEventType.OBSIDIAN_INDEX_PROGRESS,
            {
                "sync_status": sync_status.value,
                "indexed_notes": indexed_notes,
                "total_notes": total_notes,
                "last_note_path": last_note_path,
            },
        )

    async def get_status(self) -> ObsidianStatus:
        conn = await self._db.open_connection()
        try:
            if self._vault_path is not None:
                vault_str = str(self._vault_path)
                n_cur = await conn.execute(
                    "SELECT COUNT(*) AS cnt, MAX(last_indexed_at) AS latest FROM obsidian_notes WHERE vault_path = ?;",
                    (vault_str,),
                )
                n_row = await n_cur.fetchone()
                await n_cur.close()

                c_cur = await conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM obsidian_chunks c
                    INNER JOIN obsidian_notes n ON n.id = c.note_id
                    WHERE n.vault_path = ?;
                    """,
                    (vault_str,),
                )
                c_row = await c_cur.fetchone()
                await c_cur.close()
            else:
                n_cur = await conn.execute(
                    "SELECT COUNT(*) AS cnt, MAX(last_indexed_at) AS latest FROM obsidian_notes;"
                )
                n_row = await n_cur.fetchone()
                await n_cur.close()

                c_cur = await conn.execute("SELECT COUNT(*) AS cnt FROM obsidian_chunks;")
                c_row = await c_cur.fetchone()
                await c_cur.close()
        finally:
            await conn.close()

        notes_count = int(n_row["cnt"]) if n_row else 0
        chunks_count = int(c_row["cnt"]) if c_row else 0
        latest = n_row["latest"] if n_row else None

        return ObsidianStatus(
            vault_path=str(self._vault_path) if self._vault_path else (
                str(self._settings.obsidian_vault) if self._settings.obsidian_vault else None
            ),
            vault_configured=self._vault_path is not None,
            sync_status=self._sync_status,
            watcher_active=self.watcher_active,
            embedding_mode=self._embedding_mode,
            embedding_dim=EMBEDDING_DIM,
            sqlite_vec_available=self._db.sqlite_vec_available,
            notes_count=notes_count,
            chunks_count=chunks_count,
            last_indexed_at=self._last_indexed_at or latest,
            last_error=self._last_error,
        )

    async def configure_vault(
        self,
        *,
        vault_path: str,
        embedding_mode: ObsidianEmbeddingMode | None = None,
        auto_reindex: bool = True,
    ) -> ObsidianStatus:
        candidate = Path(vault_path)
        if not candidate.exists() or not candidate.is_dir():
            raise FileNotFoundError(f"Obsidian Vault directory does not exist: {vault_path}")

        resolver = SafePathResolver(base_dir=candidate)
        resolved_vault = resolver.resolve(".", must_exist=True)
        if not resolved_vault.is_dir():
            raise ValueError(f"Obsidian Vault path must be a directory: {resolved_vault}")

        effective_mode = embedding_mode or self._embedding_mode
        mode_changed = effective_mode != self._embedding_mode
        vault_changed = self._vault_path != resolved_vault

        await self.stop_watcher()
        self._resolver = resolver
        self._vault_path = resolved_vault
        self._embedding_mode = effective_mode
        self._embedder = self._build_embedder(effective_mode)
        self._last_error = None
        self._sync_status = ObsidianSyncStatus.IDLE

        emb_literal: Any = effective_mode.value
        self._settings.persist_obsidian_config(
            vault_path=resolved_vault,
            embedding_mode=emb_literal,
        )

        await self._audit.log_event(
            event_type="OBSIDIAN_VAULT_CONFIGURED",
            actor="user",
            severity=AuditSeverity.INFO,
            payload={
                "vault_path": str(resolved_vault),
                "embedding_mode": effective_mode.value,
            },
        )

        if auto_reindex:
            await self.reindex_all(full=mode_changed or vault_changed)

        await self.start_watcher()
        return await self.get_status()

    async def _delete_note_record(
        self,
        conn: Any,
        *,
        vault_str: str,
        rel_path: str,
    ) -> int:
        cur = await conn.execute(
            "SELECT id FROM obsidian_notes WHERE vault_path = ? AND rel_path = ?;",
            (vault_str, rel_path),
        )
        row = await cur.fetchone()
        await cur.close()
        if row is None:
            return 0
        note_id = str(row["id"])

        if self._db.sqlite_vec_available:
            c_cur = await conn.execute(
                "SELECT id FROM obsidian_chunks WHERE note_id = ?;",
                (note_id,),
            )
            chunk_ids = [int(r["id"]) for r in await c_cur.fetchall()]
            await c_cur.close()
            if chunk_ids:
                placeholders = ",".join("?" for _ in chunk_ids)
                await conn.execute(
                    f"DELETE FROM obsidian_chunks_vec WHERE chunk_id IN ({placeholders});",
                    tuple(chunk_ids),
                )

        await conn.execute("DELETE FROM obsidian_notes WHERE id = ?;", (note_id,))
        return 1

    async def _index_parsed_note(
        self,
        *,
        vault_str: str,
        rel_path: str,
        raw_text: str,
        force: bool = False,
    ) -> tuple[bool, int]:
        parsed = parse_obsidian_markdown(rel_path=rel_path, raw_text=raw_text)
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT id, content_hash FROM obsidian_notes WHERE vault_path = ? AND rel_path = ?;",
                (vault_str, parsed.rel_path),
            )
            existing = await cur.fetchone()
            await cur.close()

            if existing is not None and not force and str(existing["content_hash"]) == parsed.content_hash:
                c_cur = await conn.execute(
                    "SELECT COUNT(*) FROM obsidian_chunks WHERE note_id = ?;",
                    (existing["id"],),
                )
                cnt_row = await c_cur.fetchone()
                await c_cur.close()
                return False, int(cnt_row[0]) if cnt_row else 0
        finally:
            await conn.close()

        # Compute embeddings outside SQLite write transaction.
        vectors: list[list[float]] = []
        if (
            self._db.sqlite_vec_available
            and self._embedding_mode != ObsidianEmbeddingMode.FTS_ONLY
            and parsed.chunks
        ):
            chunk_inputs = [
                f"{parsed.title}\n{c.heading_path}\n{c.content}" for c in parsed.chunks
            ]
            vectors = await self._embedder.embed_texts(chunk_inputs)

        conn = await self._db.open_connection()
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            cur = await conn.execute(
                "SELECT id FROM obsidian_notes WHERE vault_path = ? AND rel_path = ?;",
                (vault_str, parsed.rel_path),
            )
            existing = await cur.fetchone()
            await cur.close()
            note_id = str(existing["id"]) if existing is not None else uuid4().hex

            await conn.execute(
                """
                INSERT INTO obsidian_notes (
                    id, vault_path, rel_path, title, frontmatter_json, tags_json,
                    outgoing_links_json, content_hash, word_count, sync_status,
                    last_indexed_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'IDLE', ?, ?)
                ON CONFLICT(vault_path, rel_path) DO UPDATE SET
                    title = excluded.title,
                    frontmatter_json = excluded.frontmatter_json,
                    tags_json = excluded.tags_json,
                    outgoing_links_json = excluded.outgoing_links_json,
                    content_hash = excluded.content_hash,
                    word_count = excluded.word_count,
                    sync_status = 'IDLE',
                    last_indexed_at = excluded.last_indexed_at,
                    updated_at = excluded.updated_at;
                """,
                (
                    note_id,
                    vault_str,
                    parsed.rel_path,
                    parsed.title,
                    json.dumps(parsed.frontmatter, ensure_ascii=False),
                    json.dumps(parsed.tags, ensure_ascii=False),
                    json.dumps(parsed.outgoing_links, ensure_ascii=False),
                    parsed.content_hash,
                    parsed.word_count,
                    now,
                    now,
                ),
            )

            if self._db.sqlite_vec_available:
                old_cur = await conn.execute(
                    "SELECT id FROM obsidian_chunks WHERE note_id = ?;",
                    (note_id,),
                )
                old_ids = [int(r["id"]) for r in await old_cur.fetchall()]
                await old_cur.close()
                if old_ids:
                    placeholders = ",".join("?" for _ in old_ids)
                    await conn.execute(
                        f"DELETE FROM obsidian_chunks_vec WHERE chunk_id IN ({placeholders});",
                        tuple(old_ids),
                    )

            await conn.execute("DELETE FROM obsidian_chunks WHERE note_id = ?;", (note_id,))

            for idx, chunk in enumerate(parsed.chunks):
                ins_cur = await conn.execute(
                    """
                    INSERT INTO obsidian_chunks (
                        note_id, chunk_index, heading_path, content, token_count, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        note_id,
                        chunk.chunk_index,
                        chunk.heading_path,
                        chunk.content,
                        chunk.token_count,
                        now,
                    ),
                )
                chunk_rowid = ins_cur.lastrowid
                await ins_cur.close()
                if (
                    self._db.sqlite_vec_available
                    and chunk_rowid is not None
                    and idx < len(vectors)
                ):
                    await conn.execute(
                        "INSERT INTO obsidian_chunks_vec (chunk_id, embedding) VALUES (?, ?);",
                        (int(chunk_rowid), _serialize_float32(vectors[idx])),
                    )

            await conn.commit()
            return True, len(parsed.chunks)
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()

    def _collect_markdown_files(self) -> list[tuple[str, Path]]:
        if self._vault_path is None or self._resolver is None:
            return []
        collected: list[tuple[str, Path]] = []
        for path in sorted(self._vault_path.rglob("*.md")):
            try:
                rel = path.relative_to(self._vault_path).as_posix()
            except ValueError:
                continue
            if _is_ignored_rel_path(rel):
                continue
            try:
                safe_path = self._resolver.resolve(rel, must_exist=True)
            except (PathSecurityError, FileNotFoundError):
                continue
            if safe_path.is_file():
                collected.append((rel, safe_path))
        return collected

    async def reindex_all(self, *, full: bool = False) -> ObsidianReindexResponse:
        if self._vault_path is None or self._resolver is None:
            status_obj = await self.get_status()
            return ObsidianReindexResponse(
                status=status_obj,
                indexed_notes=0,
                skipped_notes=0,
                deleted_notes=0,
                total_chunks=status_obj.chunks_count,
            )

        async with self._index_lock:
            vault_str = str(self._vault_path)
            indexed_count = 0
            skipped_count = 0
            deleted_count = 0
            total_chunks = 0

            try:
                await self._emit_progress(ObsidianSyncStatus.SCANNING, 0, 0, None)
                files = self._collect_markdown_files()
                total_files = len(files)
                present_rel_paths = {rel for rel, _p in files}

                # Remove deleted notes (and stale notes from previously switched vaults)
                conn = await self._db.open_connection()
                try:
                    cur = await conn.execute(
                        "SELECT vault_path, rel_path FROM obsidian_notes;"
                    )
                    existing_rows = list(await cur.fetchall())
                    await cur.close()
                    await conn.execute("BEGIN IMMEDIATE;")
                    for row in existing_rows:
                        row_vault = str(row["vault_path"])
                        row_rel = str(row["rel_path"])
                        if row_vault != vault_str or row_rel not in present_rel_paths:
                            deleted_count += await self._delete_note_record(
                                conn,
                                vault_str=row_vault,
                                rel_path=row_rel,
                            )
                    await conn.commit()
                except Exception:
                    await conn.rollback()
                    raise
                finally:
                    await conn.close()

                await self._emit_progress(
                    ObsidianSyncStatus.EMBEDDING,
                    0,
                    total_files,
                    None,
                )

                for pos, (rel_path, safe_path) in enumerate(files, start=1):
                    raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
                    changed, chunk_cnt = await self._index_parsed_note(
                        vault_str=vault_str,
                        rel_path=rel_path,
                        raw_text=raw_text,
                        force=full,
                    )
                    total_chunks += chunk_cnt
                    if changed:
                        indexed_count += 1
                    else:
                        skipped_count += 1
                    await self._emit_progress(
                        ObsidianSyncStatus.EMBEDDING,
                        pos,
                        total_files,
                        rel_path,
                    )

                self._last_indexed_at = utc_now_iso()
                self._last_error = None
                await self._emit_progress(
                    ObsidianSyncStatus.IDLE,
                    total_files,
                    total_files,
                    files[-1][0] if files else None,
                )
            except Exception as exc:
                self._last_error = str(exc)
                await self._emit_progress(ObsidianSyncStatus.ERROR, indexed_count, 0, None)
                raise

            status_obj = await self.get_status()
            return ObsidianReindexResponse(
                status=status_obj,
                indexed_notes=indexed_count,
                skipped_notes=skipped_count,
                deleted_notes=deleted_count,
                total_chunks=total_chunks,
            )

    async def index_single_note(self, *, rel_path: str) -> tuple[bool, int]:
        """Synchronously reindex a single Markdown note inside the configured Vault."""
        if self._vault_path is None or self._resolver is None:
            raise ValueError("Obsidian Vault is not configured.")
        norm_key = rel_path.replace("\\", "/").lstrip("/")
        pending_task = self._debounce_tasks.pop(norm_key, None)
        if pending_task is not None and not pending_task.done():
            pending_task.cancel()

        async with self._index_lock:
            vault_str = str(self._vault_path)
            safe_path = self._resolver.resolve(norm_key, must_exist=True)
            if not safe_path.is_file():
                raise FileNotFoundError(f"Note is not a file: {norm_key}")
            norm_rel = safe_path.relative_to(self._vault_path).as_posix()
            if _is_ignored_rel_path(norm_rel):
                raise PathSecurityError(
                    f"Path is inside an ignored or unsupported vault folder: {norm_rel!r}"
                )
            await self._emit_progress(ObsidianSyncStatus.EMBEDDING, 0, 1, norm_rel)
            try:
                raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
                changed, chunk_cnt = await self._index_parsed_note(
                    vault_str=vault_str,
                    rel_path=norm_rel,
                    raw_text=raw_text,
                    force=True,
                )
                self._last_indexed_at = utc_now_iso()
                self._last_error = None
                await self._emit_progress(ObsidianSyncStatus.IDLE, 1, 1, norm_rel)
                return changed, chunk_cnt
            except Exception as exc:
                self._last_error = str(exc)
                await self._emit_progress(ObsidianSyncStatus.ERROR, 0, 1, norm_rel)
                raise

    def _enqueue_watch_event(self, raw_path: str, deleted: bool) -> None:
        if self._vault_path is None or self._loop is None:
            return
        try:
            rel_path = Path(raw_path).resolve(strict=False).relative_to(self._vault_path).as_posix()
        except ValueError:
            return
        if _is_ignored_rel_path(rel_path):
            return

        prev_task = self._debounce_tasks.pop(rel_path, None)
        if prev_task is not None and not prev_task.done():
            prev_task.cancel()

        async def _debounced() -> None:
            try:
                await asyncio.sleep(self._debounce_sec)
                await self._process_single_watch_change(rel_path, deleted=deleted)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Watchdog processing failed for %s: %s",
                    rel_path,
                    exc,
                    extra={"event": "obsidian_watch_error"},
                )
            finally:
                self._debounce_tasks.pop(rel_path, None)

        self._debounce_tasks[rel_path] = self._loop.create_task(_debounced())

    async def _process_single_watch_change(self, rel_path: str, *, deleted: bool) -> None:
        if self._vault_path is None or self._resolver is None:
            return
        async with self._index_lock:
            vault_str = str(self._vault_path)
            if deleted:
                conn = await self._db.open_connection()
                try:
                    await conn.execute("BEGIN IMMEDIATE;")
                    await self._delete_note_record(conn, vault_str=vault_str, rel_path=rel_path)
                    await conn.commit()
                finally:
                    await conn.close()
                await self._emit_progress(ObsidianSyncStatus.IDLE, 0, 0, rel_path)
                return

            try:
                safe_path = self._resolver.resolve(rel_path, must_exist=True)
            except (PathSecurityError, FileNotFoundError):
                conn = await self._db.open_connection()
                try:
                    await conn.execute("BEGIN IMMEDIATE;")
                    await self._delete_note_record(conn, vault_str=vault_str, rel_path=rel_path)
                    await conn.commit()
                finally:
                    await conn.close()
                return

            if not safe_path.is_file():
                return

            await self._emit_progress(ObsidianSyncStatus.EMBEDDING, 0, 1, rel_path)
            raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
            await self._index_parsed_note(
                vault_str=vault_str,
                rel_path=rel_path,
                raw_text=raw_text,
                force=False,
            )
            self._last_indexed_at = utc_now_iso()
            await self._emit_progress(ObsidianSyncStatus.IDLE, 1, 1, rel_path)

    async def start_watcher(self) -> bool:
        if self._vault_path is None or not self._vault_path.is_dir():
            return False
        if self.watcher_active:
            return True

        self._loop = asyncio.get_running_loop()
        handler = _ObsidianWatchHandler(self, self._loop)
        observer = Observer()
        observer.schedule(handler, str(self._vault_path), recursive=True)
        observer.start()
        self._observer = observer
        logger.info(
            "Obsidian watchdog started on %s (debounce=%.2fs)",
            self._vault_path,
            self._debounce_sec,
            extra={"event": "obsidian_watcher_started"},
        )
        return True

    async def stop_watcher(self) -> None:
        for task in list(self._debounce_tasks.values()):
            if not task.done():
                task.cancel()
        if self._debounce_tasks:
            await asyncio.gather(*self._debounce_tasks.values(), return_exceptions=True)
        self._debounce_tasks.clear()

        if self._observer is not None:
            observer = self._observer
            self._observer = None
            with suppress(Exception):
                observer.stop()
                await asyncio.to_thread(observer.join, 3.0)
