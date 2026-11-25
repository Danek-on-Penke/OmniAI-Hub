"""Hybrid RRF search (FTS5 BM25 + sqlite-vec KNN) and safe note reader for Obsidian Vault."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.core.database import DatabaseManager
from app.core.models import (
    ObsidianEmbeddingMode,
    ObsidianNoteDetail,
    ObsidianNoteSummary,
    ObsidianSearchChunk,
    ObsidianSearchResponse,
)
from app.core.security import PathSecurityError
from app.memory.obsidian_indexer import ObsidianIndexerService, _serialize_float32
from app.memory.obsidian_parser import parse_obsidian_markdown

_QUERY_TERM_RE = re.compile(r"[0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_]+")
RRF_K = 60.0


def _build_fts5_match_expr(query: str) -> str | None:
    terms = _QUERY_TERM_RE.findall(query.strip())
    if not terms:
        return None
    deduped: list[str] = []
    seen: set[str] = set()
    for term in terms[:16]:
        low = term.lower()
        if low not in seen:
            seen.add(low)
            escaped = term.replace('"', '""')
            deduped.append(f'"{escaped}"')
    return " OR ".join(deduped)


def _format_citation(note_title: str, heading_path: str) -> str:
    if not heading_path or heading_path.strip() == note_title.strip():
        return f"[[{note_title}]]"
    return f"[[{note_title}#{heading_path}]]"


class ObsidianSearchService:
    """Executes FTS5, sqlite-vec, and RRF hybrid search plus SafePathResolver note reads."""

    def __init__(self, *, db: DatabaseManager, indexer: ObsidianIndexerService) -> None:
        self._db = db
        self._indexer = indexer

    @staticmethod
    def _matches_filters(
        *,
        rel_path: str,
        note_tags: list[str],
        filter_tags: list[str],
        folder: str | None,
    ) -> bool:
        if folder:
            norm_folder = folder.replace("\\", "/").strip("/")
            if norm_folder and not rel_path.startswith(f"{norm_folder}/") and rel_path != norm_folder:
                return False
        if filter_tags:
            note_tags_low = {t.lower().lstrip("#") for t in note_tags}
            req_low = {t.lower().lstrip("#") for t in filter_tags if t.strip()}
            if req_low and not (note_tags_low & req_low):
                return False
        return True

    async def search(
        self,
        *,
        query: str,
        tags: list[str] | None = None,
        folder: str | None = None,
        mode: str = "hybrid",
        limit: int = 8,
    ) -> ObsidianSearchResponse:
        vault = self._indexer.vault_path
        if vault is None:
            return ObsidianSearchResponse(
                query=query,
                mode_used="unconfigured",
                total_hits=0,
                chunks=[],
            )

        vault_str = str(vault)
        filter_tags = tags or []
        candidate_pool = max(30, limit * 4)

        fts_ranks: dict[int, int] = {}
        vec_ranks: dict[int, int] = {}
        chunk_rows: dict[int, dict[str, Any]] = {}

        use_fts = mode in {"hybrid", "fts"}
        use_vec = (
            mode in {"hybrid", "vec"}
            and self._db.sqlite_vec_available
            and self._indexer.embedding_mode != ObsidianEmbeddingMode.FTS_ONLY
        )

        # 1. Compute query embedding if vector search is active (outside DB connection)
        query_blob: bytes | None = None
        if use_vec:
            vec = await self._indexer.embedder.embed_query(query)
            if vec and any(abs(v) > 1e-9 for v in vec):
                query_blob = _serialize_float32(vec)
            else:
                use_vec = False

        conn = await self._db.open_connection()
        try:
            if use_fts:
                match_expr = _build_fts5_match_expr(query)
                if match_expr:
                    cur = await conn.execute(
                        """
                        SELECT
                            c.id AS chunk_id,
                            c.note_id,
                            c.heading_path,
                            c.content,
                            c.token_count,
                            n.rel_path,
                            n.title,
                            n.tags_json,
                            bm25(obsidian_chunks_fts) AS bm25_score
                        FROM obsidian_chunks_fts f
                        INNER JOIN obsidian_chunks c ON c.id = f.rowid
                        INNER JOIN obsidian_notes n ON n.id = c.note_id
                        WHERE obsidian_chunks_fts MATCH ? AND n.vault_path = ?
                        ORDER BY bm25_score ASC
                        LIMIT ?;
                        """,
                        (match_expr, vault_str, candidate_pool),
                    )
                    fts_rows = list(await cur.fetchall())
                    await cur.close()

                    rank = 0
                    for row in fts_rows:
                        row_tags: list[str] = json.loads(str(row["tags_json"] or "[]"))
                        rel_path = str(row["rel_path"])
                        if not self._matches_filters(
                            rel_path=rel_path,
                            note_tags=row_tags,
                            filter_tags=filter_tags,
                            folder=folder,
                        ):
                            continue
                        rank += 1
                        cid = int(row["chunk_id"])
                        fts_ranks[cid] = rank
                        chunk_rows[cid] = {
                            "chunk_id": cid,
                            "note_id": str(row["note_id"]),
                            "rel_path": rel_path,
                            "note_title": str(row["title"]),
                            "heading_path": str(row["heading_path"]),
                            "content": str(row["content"]),
                            "tags": row_tags,
                            "token_count": int(row["token_count"]),
                        }
                        if rank >= 30:
                            break

            if use_vec and query_blob is not None:
                v_cur = await conn.execute(
                    """
                    SELECT chunk_id, distance
                    FROM obsidian_chunks_vec
                    WHERE embedding MATCH ? AND k = ?
                    ORDER BY distance ASC;
                    """,
                    (query_blob, candidate_pool),
                )
                vec_hits = list(await v_cur.fetchall())
                await v_cur.close()

                if vec_hits:
                    hit_ids = [int(r["chunk_id"]) for r in vec_hits]
                    placeholders = ",".join("?" for _ in hit_ids)
                    meta_cur = await conn.execute(
                        f"""
                        SELECT
                            c.id AS chunk_id,
                            c.note_id,
                            c.heading_path,
                            c.content,
                            c.token_count,
                            n.rel_path,
                            n.title,
                            n.tags_json
                        FROM obsidian_chunks c
                        INNER JOIN obsidian_notes n ON n.id = c.note_id
                        WHERE c.id IN ({placeholders}) AND n.vault_path = ?;
                        """,
                        (*hit_ids, vault_str),
                    )
                    meta_by_id = {int(r["chunk_id"]): dict(r) for r in await meta_cur.fetchall()}
                    await meta_cur.close()

                    rank = 0
                    for vr in vec_hits:
                        cid = int(vr["chunk_id"])
                        meta = meta_by_id.get(cid)
                        if meta is None:
                            continue
                        row_tags = json.loads(str(meta["tags_json"] or "[]"))
                        rel_path = str(meta["rel_path"])
                        if not self._matches_filters(
                            rel_path=rel_path,
                            note_tags=row_tags,
                            filter_tags=filter_tags,
                            folder=folder,
                        ):
                            continue
                        rank += 1
                        vec_ranks[cid] = rank
                        if cid not in chunk_rows:
                            chunk_rows[cid] = {
                                "chunk_id": cid,
                                "note_id": str(meta["note_id"]),
                                "rel_path": rel_path,
                                "note_title": str(meta["title"]),
                                "heading_path": str(meta["heading_path"]),
                                "content": str(meta["content"]),
                                "tags": row_tags,
                                "token_count": int(meta["token_count"]),
                            }
                        if rank >= 30:
                            break
        finally:
            await conn.close()

        scored: list[ObsidianSearchChunk] = []
        for cid, meta in chunk_rows.items():
            f_rank = fts_ranks.get(cid)
            v_rank = vec_ranks.get(cid)
            rrf = 0.0
            if f_rank is not None:
                rrf += 1.0 / (RRF_K + f_rank)
            if v_rank is not None:
                rrf += 1.0 / (RRF_K + v_rank)
            scored.append(
                ObsidianSearchChunk(
                    chunk_id=cid,
                    note_id=str(meta["note_id"]),
                    rel_path=str(meta["rel_path"]),
                    note_title=str(meta["note_title"]),
                    heading_path=str(meta["heading_path"]),
                    citation=_format_citation(str(meta["note_title"]), str(meta["heading_path"])),
                    content=str(meta["content"]),
                    tags=list(meta["tags"]),
                    token_count=int(meta["token_count"]),
                    rrf_score=round(rrf, 6),
                    fts_rank=f_rank,
                    vec_rank=v_rank,
                )
            )

        scored.sort(
            key=lambda item: (
                -item.rrf_score,
                item.fts_rank if item.fts_rank is not None else 9999,
                item.vec_rank if item.vec_rank is not None else 9999,
                item.chunk_id,
            )
        )

        if use_fts and use_vec:
            mode_used = "hybrid_rrf"
        elif use_vec:
            mode_used = "vec_only"
        else:
            mode_used = "fts_only"

        top_chunks = scored[:limit]
        return ObsidianSearchResponse(
            query=query,
            mode_used=mode_used,
            total_hits=len(scored),
            chunks=top_chunks,
        )

    async def list_notes(self, *, query: str | None = None, limit: int = 30) -> list[ObsidianNoteSummary]:
        vault = self._indexer.vault_path
        if vault is None:
            return []
        vault_str = str(vault)
        conn = await self._db.open_connection()
        try:
            if query and query.strip():
                like_q = f"%{query.strip()}%"
                cur = await conn.execute(
                    """
                    SELECT id, rel_path, title, tags_json, word_count, last_indexed_at
                    FROM obsidian_notes
                    WHERE vault_path = ? AND (rel_path LIKE ? OR title LIKE ? OR tags_json LIKE ?)
                    ORDER BY updated_at DESC, rel_path ASC
                    LIMIT ?;
                    """,
                    (vault_str, like_q, like_q, like_q, limit),
                )
            else:
                cur = await conn.execute(
                    """
                    SELECT id, rel_path, title, tags_json, word_count, last_indexed_at
                    FROM obsidian_notes
                    WHERE vault_path = ?
                    ORDER BY updated_at DESC, rel_path ASC
                    LIMIT ?;
                    """,
                    (vault_str, limit),
                )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        return [
            ObsidianNoteSummary(
                id=str(r["id"]),
                rel_path=str(r["rel_path"]),
                title=str(r["title"]),
                tags=json.loads(str(r["tags_json"] or "[]")),
                word_count=int(r["word_count"] or 0),
                last_indexed_at=r["last_indexed_at"],
            )
            for r in rows
        ]

    async def read_note(self, *, rel_path: str, section: str | None = None) -> ObsidianNoteDetail:
        resolver = self._indexer.resolver
        vault = self._indexer.vault_path
        if resolver is None or vault is None:
            raise FileNotFoundError("Obsidian Vault is not configured.")

        safe_path = resolver.resolve(rel_path, must_exist=True)
        if not safe_path.is_file():
            raise FileNotFoundError(f"Note is not a file: {rel_path}")

        norm_rel = Path(safe_path).relative_to(vault).as_posix()
        raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
        parsed = parse_obsidian_markdown(rel_path=norm_rel, raw_text=raw_text)

        content_out = raw_text
        if section and section.strip():
            sec_low = section.strip().lower()
            matched_chunks = [
                c.content
                for c in parsed.chunks
                if sec_low in c.heading_path.lower()
            ]
            if not matched_chunks:
                raise FileNotFoundError(f"Section {section!r} not found in {norm_rel}")
            content_out = "\n\n".join(matched_chunks)

        return ObsidianNoteDetail(
            rel_path=parsed.rel_path,
            title=parsed.title,
            frontmatter=parsed.frontmatter,
            tags=parsed.tags,
            outgoing_links=parsed.outgoing_links,
            sections=parsed.sections,
            content=content_out,
        )

    async def resolve_note_or_query_chunks(
        self,
        ref: str,
        *,
        limit: int = 4,
    ) -> list[ObsidianSearchChunk]:
        """Resolve an @obsidian:<rel_path_or_query> reference to ranked chunks."""
        cleaned = ref.strip()
        if not cleaned:
            return []

        vault = self._indexer.vault_path
        resolver = self._indexer.resolver
        if vault is not None and resolver is not None and cleaned.lower().endswith(".md"):
            try:
                safe_path = resolver.resolve(cleaned, must_exist=True)
                norm_rel = safe_path.relative_to(vault).as_posix()
                conn = await self._db.open_connection()
                try:
                    cur = await conn.execute(
                        """
                        SELECT
                            c.id AS chunk_id, c.note_id, c.heading_path, c.content, c.token_count,
                            n.rel_path, n.title, n.tags_json
                        FROM obsidian_chunks c
                        INNER JOIN obsidian_notes n ON n.id = c.note_id
                        WHERE n.vault_path = ? AND n.rel_path = ?
                        ORDER BY c.chunk_index ASC
                        LIMIT ?;
                        """,
                        (str(vault), norm_rel, limit),
                    )
                    rows = list(await cur.fetchall())
                    await cur.close()
                finally:
                    await conn.close()
                if rows:
                    return [
                        ObsidianSearchChunk(
                            chunk_id=int(r["chunk_id"]),
                            note_id=str(r["note_id"]),
                            rel_path=str(r["rel_path"]),
                            note_title=str(r["title"]),
                            heading_path=str(r["heading_path"]),
                            citation=_format_citation(str(r["title"]), str(r["heading_path"])),
                            content=str(r["content"]),
                            tags=json.loads(str(r["tags_json"] or "[]")),
                            token_count=int(r["token_count"]),
                            rrf_score=1.0,
                        )
                        for r in rows
                    ]
                # File exists on disk even if not yet indexed: parse directly!
                parsed = parse_obsidian_markdown(
                    rel_path=norm_rel,
                    raw_text=safe_path.read_text(encoding="utf-8", errors="replace"),
                )
                return [
                    ObsidianSearchChunk(
                        chunk_id=0,
                        note_id="direct",
                        rel_path=parsed.rel_path,
                        note_title=parsed.title,
                        heading_path=c.heading_path,
                        citation=_format_citation(parsed.title, c.heading_path),
                        content=c.content,
                        tags=parsed.tags,
                        token_count=c.token_count,
                        rrf_score=1.0,
                    )
                    for c in parsed.chunks[:limit]
                ]
            except (PathSecurityError, FileNotFoundError):
                pass

        res = await self.search(query=cleaned, mode="hybrid", limit=limit)
        return res.chunks
