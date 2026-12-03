"""Hybrid RRF search (FTS5 BM25 + sqlite-vec KNN) and safe note reader for Obsidian Vault."""

from __future__ import annotations

import json
import os
import posixpath
import re
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from app.core.database import DatabaseManager
from app.core.models import (
    ObsidianEmbeddingMode,
    ObsidianGraphEdge,
    ObsidianGraphNode,
    ObsidianGraphResponse,
    ObsidianGraphStats,
    ObsidianNoteDetail,
    ObsidianNoteSaveResponse,
    ObsidianNoteSummary,
    ObsidianSearchChunk,
    ObsidianSearchResponse,
)
from app.core.security import PathSecurityError
from app.memory.obsidian_indexer import (
    ObsidianIndexerService,
    _is_ignored_rel_path,
    _serialize_float32,
)
from app.memory.obsidian_parser import extract_graph_links, parse_obsidian_markdown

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

    async def save_note(self, *, raw_path: str, content: str) -> ObsidianNoteSaveResponse:
        """Safely validate path within Vault, write UTF-8 atomically, and immediately reindex the note."""
        resolver = self._indexer.resolver
        vault = self._indexer.vault_path
        if resolver is None or vault is None:
            raise ValueError("Obsidian Vault is not configured.")

        cleaned = raw_path.strip().replace("\\", "/")
        if not cleaned or cleaned.endswith("/"):
            raise ValueError("Note path must be a non-empty relative Markdown file path.")

        # Block any '..' path-traversal segment explicitly before delegating to SafePathResolver
        segments = [seg for seg in cleaned.split("/") if seg]
        if any(seg == ".." for seg in segments):
            raise PathSecurityError(f"Path traversal ('..') is forbidden: {raw_path!r}")

        if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha()):
            raise PathSecurityError(f"Absolute paths outside the relative vault namespace are forbidden: {raw_path!r}")

        if Path(cleaned).suffix.lower() != ".md":
            raise ValueError("Only Markdown (.md) note paths are allowed.")

        dest_path = resolver.resolve(cleaned, must_exist=False)
        norm_rel = dest_path.relative_to(vault).as_posix()
        if _is_ignored_rel_path(norm_rel):
            raise PathSecurityError(f"Writing inside reserved or hidden Vault folders is forbidden: {norm_rel!r}")

        if dest_path.exists() and dest_path.is_dir():
            raise ValueError(f"Target path is an existing directory: {norm_rel}")

        existed_before = dest_path.exists()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dest_path.with_name(f".{dest_path.name}.{uuid4().hex}.tmp")
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, dest_path)
        except Exception:
            with suppress(OSError):
                if tmp_path.exists():
                    tmp_path.unlink()
            raise

        _changed, chunks_count = await self._indexer.index_single_note(rel_path=norm_rel)
        parsed = parse_obsidian_markdown(rel_path=norm_rel, raw_text=content)
        return ObsidianNoteSaveResponse(
            rel_path=parsed.rel_path,
            title=parsed.title,
            frontmatter=parsed.frontmatter,
            tags=parsed.tags,
            outgoing_links=parsed.outgoing_links,
            sections=parsed.sections,
            content=content,
            created=not existed_before,
            indexed=True,
            chunks_count=chunks_count,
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

    async def build_graph(self, *, max_nodes: int = 250) -> ObsidianGraphResponse:
        """Build a note relationship graph from indexed Obsidian notes, [[wikilinks]], and relative markdown links."""
        vault = self._indexer.vault_path
        if vault is None:
            return ObsidianGraphResponse(
                vault_configured=False,
                nodes=[],
                edges=[],
                stats=ObsidianGraphStats(total_nodes=0, total_edges=0, folders=[]),
            )

        vault_str = str(vault)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT id, rel_path, title, tags_json, outgoing_links_json
                FROM obsidian_notes
                WHERE vault_path = ?
                ORDER BY updated_at DESC, rel_path ASC;
                """,
                (vault_str,),
            )
            note_rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        if not note_rows:
            return ObsidianGraphResponse(
                vault_configured=False,
                nodes=[],
                edges=[],
                stats=ObsidianGraphStats(total_nodes=0, total_edges=0, folders=[]),
            )

        def _strip_md_ext(path_str: str) -> str:
            low = path_str.lower()
            if low.endswith(".markdown"):
                return path_str[:-9]
            if low.endswith(".md"):
                return path_str[:-3]
            return path_str

        def _folder_of(rel_path: str) -> str:
            parent = posixpath.dirname(rel_path)
            return "" if parent in {"", "."} else parent

        nodes_by_id: dict[str, ObsidianGraphNode] = {}
        by_rel_lower: dict[str, str] = {}
        by_no_ext_lower: dict[str, str] = {}
        by_stem_lower: dict[str, list[str]] = {}
        by_title_lower: dict[str, list[str]] = {}
        stored_links_by_rel: dict[str, list[str]] = {}

        for row in note_rows:
            rel_path = str(row["rel_path"]).replace("\\", "/").lstrip("/")
            title = str(row["title"] or Path(rel_path).stem)
            tags = [str(t) for t in json.loads(str(row["tags_json"] or "[]")) if str(t).strip()]
            stored_links = [
                str(link)
                for link in json.loads(str(row["outgoing_links_json"] or "[]"))
                if str(link).strip()
            ]
            stored_links_by_rel[rel_path] = stored_links

            node = ObsidianGraphNode(
                id=rel_path,
                title=title,
                path=rel_path,
                folder=_folder_of(rel_path),
                tags=tags,
                degree=0,
                unresolved=False,
            )
            nodes_by_id[rel_path] = node
            by_rel_lower[rel_path.lower()] = rel_path
            by_no_ext_lower[_strip_md_ext(rel_path).lower()] = rel_path
            by_stem_lower.setdefault(Path(rel_path).stem.lower(), []).append(rel_path)
            by_title_lower.setdefault(title.strip().lower(), []).append(rel_path)

        resolver = self._indexer.resolver

        def _pick_candidate(candidates: list[str], src_folder: str) -> str:
            if len(candidates) == 1 or not src_folder:
                return candidates[0]
            for cand in candidates:
                if _folder_of(cand) == src_folder:
                    return cand
            return candidates[0]

        def _resolve_target(
            src_rel: str,
            raw_target: str,
            kind: Literal["wikilink", "markdown"],
        ) -> str | None:
            cleaned = raw_target.strip().replace("\\", "/")
            if not cleaned:
                return None

            src_folder = _folder_of(src_rel)
            is_explicit_root = cleaned.startswith("/")
            rel_candidate = cleaned.lstrip("/")

            # 1. Resolve relative to source folder (e.g., ../other.md or sub/note.md)
            if not is_explicit_root and src_folder:
                joined = posixpath.normpath(posixpath.join(src_folder, rel_candidate))
                if not joined.startswith("..") and joined != ".":
                    joined_low = joined.lower()
                    if joined_low in by_rel_lower:
                        return by_rel_lower[joined_low]
                    joined_no_ext = _strip_md_ext(joined).lower()
                    if joined_no_ext in by_no_ext_lower:
                        return by_no_ext_lower[joined_no_ext]

            # 2. Resolve relative to vault root
            root_norm = posixpath.normpath(rel_candidate).lstrip("./")
            if not root_norm.startswith("..") and root_norm != ".":
                root_low = root_norm.lower()
                if root_low in by_rel_lower:
                    return by_rel_lower[root_low]
                root_no_ext = _strip_md_ext(root_norm).lower()
                if root_no_ext in by_no_ext_lower:
                    return by_no_ext_lower[root_no_ext]

            # 3. For wikilinks, match by note stem or display title
            if kind == "wikilink":
                stem_key = Path(_strip_md_ext(rel_candidate)).name.lower()
                if stem_key in by_stem_lower:
                    return _pick_candidate(by_stem_lower[stem_key], src_folder)
                title_key = _strip_md_ext(rel_candidate).strip().lower()
                if title_key in by_title_lower:
                    return _pick_candidate(by_title_lower[title_key], src_folder)

            # 4. Unresolved note target
            if kind == "markdown" and not is_explicit_root and src_folder:
                joined_unres = posixpath.normpath(posixpath.join(src_folder, rel_candidate))
                if joined_unres.startswith(".."):
                    return None
                unresolved_rel = joined_unres
            else:
                unresolved_rel = root_norm if not root_norm.startswith("..") else rel_candidate

            if not unresolved_rel or unresolved_rel == ".":
                return None

            norm_unres_path = (
                unresolved_rel
                if unresolved_rel.lower().endswith((".md", ".markdown"))
                else f"{unresolved_rel}.md"
            )
            unres_id = f"unresolved:{_strip_md_ext(norm_unres_path).lower()}"
            if unres_id not in nodes_by_id:
                nodes_by_id[unres_id] = ObsidianGraphNode(
                    id=unres_id,
                    title=Path(_strip_md_ext(norm_unres_path)).name or unresolved_rel,
                    path=norm_unres_path,
                    folder=_folder_of(norm_unres_path),
                    tags=[],
                    degree=0,
                    unresolved=True,
                )
            return unres_id

        raw_edges: list[ObsidianGraphEdge] = []
        seen_edges: set[tuple[str, str, Literal["wikilink", "markdown"]]] = set()
        raw_degrees: dict[str, int] = {nid: 0 for nid in nodes_by_id}

        for src_rel in list(stored_links_by_rel.keys()):
            parsed_links: list[tuple[str, Literal["wikilink", "markdown"]]] | None = None
            if resolver is not None:
                try:
                    safe_path = resolver.resolve(src_rel, must_exist=True)
                    if safe_path.is_file():
                        raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
                        parsed_links = extract_graph_links(raw_text)
                except (PathSecurityError, OSError, ValueError):
                    parsed_links = None

            effective_links: list[tuple[str, Literal["wikilink", "markdown"]]] = (
                parsed_links
                if parsed_links is not None
                else [
                    (lnk.split("#", 1)[0].strip(), "wikilink")
                    for lnk in stored_links_by_rel[src_rel]
                    if lnk.split("#", 1)[0].strip()
                ]
            )

            for raw_target, kind in effective_links:
                target_id = _resolve_target(src_rel, raw_target, kind)
                if target_id is None or target_id == src_rel:
                    continue
                edge_key = (src_rel, target_id, kind)
                if edge_key in seen_edges:
                    continue
                seen_edges.add(edge_key)
                raw_edges.append(ObsidianGraphEdge(source=src_rel, target=target_id, kind=kind))
                raw_degrees[src_rel] = raw_degrees.get(src_rel, 0) + 1
                raw_degrees[target_id] = raw_degrees.get(target_id, 0) + 1

        all_nodes = list(nodes_by_id.values())
        for n in all_nodes:
            n.degree = raw_degrees.get(n.id, 0)

        if len(all_nodes) > max_nodes:
            all_nodes.sort(key=lambda n: (1 if n.unresolved else 0, -n.degree, n.path.lower()))
            kept_nodes = all_nodes[:max_nodes]
        else:
            all_nodes.sort(key=lambda n: (1 if n.unresolved else 0, -n.degree, n.path.lower()))
            kept_nodes = all_nodes

        kept_ids = {n.id for n in kept_nodes}
        kept_edges = [e for e in raw_edges if e.source in kept_ids and e.target in kept_ids]

        final_degrees: dict[str, int] = {n.id: 0 for n in kept_nodes}
        for edge in kept_edges:
            final_degrees[edge.source] = final_degrees.get(edge.source, 0) + 1
            final_degrees[edge.target] = final_degrees.get(edge.target, 0) + 1
        for n in kept_nodes:
            n.degree = final_degrees.get(n.id, 0)

        folders = sorted({n.folder for n in kept_nodes if n.folder and not n.unresolved})
        return ObsidianGraphResponse(
            vault_configured=True,
            nodes=kept_nodes,
            edges=kept_edges,
            stats=ObsidianGraphStats(
                total_nodes=len(kept_nodes),
                total_edges=len(kept_edges),
                folders=folders,
            ),
        )
