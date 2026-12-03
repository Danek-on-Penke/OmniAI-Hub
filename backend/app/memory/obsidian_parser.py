"""Obsidian Markdown parser: YAML frontmatter, #tags, [[wikilinks]], and heading-aware chunking."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

import yaml

from app.memory.embeddings import estimate_tokens

MAX_CHUNK_TOKENS = 600
OVERLAP_TOKENS = 80

_FRONTMATTER_RE = re.compile(r"\A\ufeff?---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_WIKILINK_RE = re.compile(r"\[\[([^\[\]]+)\]\]")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\r\n]+)\)")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_NON_NOTE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".bmp",
    ".ico",
    ".pdf",
    ".mp3",
    ".wav",
    ".ogg",
    ".m4a",
    ".mp4",
    ".webm",
    ".mov",
    ".csv",
    ".json",
    ".yaml",
    ".yml",
    ".zip",
}
_INLINE_TAG_RE = re.compile(
    r"(?:^|\s)#([A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_][A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u04510-9_\-/]{0,63})"
)


@dataclass(slots=True)
class ParsedObsidianChunk:
    chunk_index: int
    heading_path: str
    content: str
    token_count: int


@dataclass(slots=True)
class ParsedObsidianNote:
    rel_path: str
    title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    outgoing_links: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    content_hash: str = ""
    word_count: int = 0
    chunks: list[ParsedObsidianChunk] = field(default_factory=list)
    raw_text: str = ""


def _json_safe_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe_value(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _split_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(raw_text)
    if not match:
        return {}, raw_text
    yaml_raw = match.group(1)
    body = raw_text[match.end() :]
    try:
        parsed = yaml.safe_load(yaml_raw)
    except yaml.YAMLError:
        return {}, body
    if not isinstance(parsed, dict):
        return {}, body
    return _json_safe_value(parsed), body


def _extract_tags(frontmatter: dict[str, Any], body: str) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def add_tag(raw_tag: str) -> None:
        cleaned = raw_tag.strip().lstrip("#").strip()
        if not cleaned:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            ordered.append(cleaned)

    fm_tags = frontmatter.get("tags")
    if isinstance(fm_tags, list):
        for item in fm_tags:
            if isinstance(item, str):
                add_tag(item)
    elif isinstance(fm_tags, str):
        for part in re.split(r"[,\s]+", fm_tags):
            add_tag(part)

    in_fence = False
    fence_marker = ""
    for line in body.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue
        for m in _INLINE_TAG_RE.finditer(line):
            add_tag(m.group(1))

    return ordered


def _extract_wikilinks(body: str) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    in_fence = False
    fence_marker = ""

    for line in body.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        for match in _WIKILINK_RE.finditer(line):
            raw_link = match.group(1).strip()
            target = raw_link.split("|", 1)[0].strip()
            if target and target not in seen:
                seen.add(target)
                ordered.append(target)

    return ordered


def _normalize_wikilink_target(raw_link: str) -> str | None:
    target = raw_link.strip().split("|", 1)[0].split("#", 1)[0].strip()
    if not target:
        return None
    target = target.replace("\\", "/")
    if Path(target).suffix.lower() in _NON_NOTE_EXTENSIONS:
        return None
    return target


def _normalize_markdown_link_target(raw_href: str) -> str | None:
    href = raw_href.strip()
    if not href:
        return None
    if href.startswith("<") and ">" in href:
        href = href[1 : href.index(">")].strip()
    else:
        title_match = re.match(r'^(.+?)\s+(?:"[^"]*"|\'[^\']*\')\s*$', href)
        if title_match:
            href = title_match.group(1).strip()

    href = href.split("#", 1)[0].split("?", 1)[0].strip()
    if not href:
        return None
    href = unquote(href).replace("\\", "/")
    if href.startswith("//") or _URI_SCHEME_RE.match(href):
        return None

    suffix = Path(href).suffix.lower()
    if suffix and suffix not in {".md", ".markdown"}:
        return None
    return href


def extract_graph_links(raw_text: str) -> list[tuple[str, Literal["wikilink", "markdown"]]]:
    """Extract normalized [[wikilink]] and relative [text](note.md) references outside code fences."""
    _frontmatter, body = _split_frontmatter(raw_text)
    links: list[tuple[str, Literal["wikilink", "markdown"]]] = []
    seen: set[tuple[str, Literal["wikilink", "markdown"]]] = set()
    in_fence = False
    fence_marker = ""

    for line in body.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        for match in _WIKILINK_RE.finditer(line):
            normalized = _normalize_wikilink_target(match.group(1))
            if normalized:
                pair: tuple[str, Literal["wikilink", "markdown"]] = (normalized, "wikilink")
                if pair not in seen:
                    seen.add(pair)
                    links.append(pair)

        for match in _MD_LINK_RE.finditer(line):
            normalized = _normalize_markdown_link_target(match.group(1))
            if normalized:
                pair = (normalized, "markdown")
                if pair not in seen:
                    seen.add(pair)
                    links.append(pair)

    return links


def _split_blocks_preserving_code_and_tables(text: str) -> list[str]:
    """Split section text into atomic paragraphs, fenced code blocks, and Markdown tables."""
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    fence_marker = ""
    in_table = False

    def flush() -> None:
        nonlocal current
        joined = "\n".join(current).strip()
        if joined:
            blocks.append(joined)
        current = []

    for line in text.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                if current and not in_table:
                    flush()
                in_fence = True
                fence_marker = marker
                current.append(line)
                continue
            if marker == fence_marker:
                current.append(line)
                in_fence = False
                fence_marker = ""
                flush()
                continue

        if in_fence:
            current.append(line)
            continue

        stripped = line.strip()
        is_table_line = stripped.startswith("|") and "|" in stripped[1:]
        if is_table_line:
            if not in_table and current:
                flush()
            in_table = True
            current.append(line)
            continue

        if in_table:
            in_table = False
            flush()

        if stripped == "":
            flush()
        else:
            current.append(line)

    flush()
    return blocks


def _subchunk_section(
    heading_path: str,
    section_text: str,
    *,
    max_tokens: int = MAX_CHUNK_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[str]:
    cleaned = section_text.strip()
    if not cleaned:
        return []
    if estimate_tokens(cleaned) <= max_tokens:
        return [cleaned]

    blocks = _split_blocks_preserving_code_and_tables(cleaned)
    if not blocks:
        return [cleaned]

    prefix = f"[{heading_path}]\n" if heading_path else ""
    prefix_tokens = estimate_tokens(prefix) if prefix else 0
    effective_max = max(120, max_tokens - prefix_tokens)

    chunks: list[str] = []
    current_blocks: list[str] = []
    current_tokens = 0

    for block in blocks:
        block_tokens = estimate_tokens(block)
        # If a single giant paragraph (non-code) exceeds effective_max, split by sentences/characters
        if block_tokens > effective_max and not _FENCE_RE.match(block.splitlines()[0]):
            if current_blocks:
                body = "\n\n".join(current_blocks)
                chunks.append(f"{prefix}{body}" if chunks and prefix else body)
                current_blocks = []
                current_tokens = 0
            max_chars = max(200, effective_max * 4)
            overlap_chars = max(0, min(max_chars // 3, overlap_tokens * 4))
            step = max(100, max_chars - overlap_chars)
            for start in range(0, len(block), step):
                part = block[start : start + max_chars].strip()
                if part:
                    chunks.append(f"{prefix}{part}" if chunks and prefix else part)
            continue

        if current_blocks and current_tokens + block_tokens > effective_max:
            body = "\n\n".join(current_blocks)
            chunks.append(f"{prefix}{body}" if chunks and prefix else body)

            # Build overlap tail from trailing blocks up to overlap_tokens
            overlap_blocks: list[str] = []
            acc = 0
            for prev_block in reversed(current_blocks):
                ptok = estimate_tokens(prev_block)
                if acc + ptok > overlap_tokens and overlap_blocks:
                    break
                overlap_blocks.insert(0, prev_block)
                acc += ptok
                if acc >= overlap_tokens:
                    break

            current_blocks = [*overlap_blocks, block]
            current_tokens = sum(estimate_tokens(b) for b in current_blocks)
        else:
            current_blocks.append(block)
            current_tokens += block_tokens

    if current_blocks:
        body = "\n\n".join(current_blocks)
        chunks.append(f"{prefix}{body}" if chunks and prefix else body)

    return chunks


def parse_obsidian_markdown(
    *,
    rel_path: str,
    raw_text: str,
    max_chunk_tokens: int = MAX_CHUNK_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> ParsedObsidianNote:
    """Parse an Obsidian Markdown note into metadata, links, and heading-aware chunks."""
    normalized_rel = rel_path.replace("\\", "/").lstrip("/")
    content_hash = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()
    frontmatter, body = _split_frontmatter(raw_text)
    tags = _extract_tags(frontmatter, body)
    outgoing_links = _extract_wikilinks(body)

    # First pass: split body into heading-scoped sections (ignoring fenced code blocks)
    sections_raw: list[tuple[str, list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []
    first_h1: str | None = None
    in_fence = False
    fence_marker = ""

    def current_heading_path() -> str:
        return " > ".join(text for _lvl, text in heading_stack)

    def flush_section() -> None:
        nonlocal current_lines
        joined = "\n".join(current_lines).strip()
        if joined:
            sections_raw.append((current_heading_path(), current_lines[:]))
        current_lines = []

    for line in body.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            current_lines.append(line)
            continue

        if not in_fence:
            h_match = _HEADING_RE.match(line)
            if h_match:
                flush_section()
                level = len(h_match.group(1))
                heading_text = h_match.group(2).strip()
                if level == 1 and first_h1 is None:
                    first_h1 = heading_text
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, heading_text))
                current_lines = [line]
                continue

        current_lines.append(line)

    flush_section()

    fm_title = frontmatter.get("title")
    if isinstance(fm_title, str) and fm_title.strip():
        title = fm_title.strip()
    elif first_h1:
        title = first_h1
    else:
        title = Path(normalized_rel).stem

    section_names: list[str] = []
    seen_sections: set[str] = set()
    chunks: list[ParsedObsidianChunk] = []
    chunk_idx = 0

    for h_path, lines in sections_raw:
        section_text = "\n".join(lines).strip()
        if not section_text:
            continue
        effective_heading = h_path or title
        if h_path and h_path not in seen_sections:
            seen_sections.add(h_path)
            section_names.append(h_path)

        subchunks = _subchunk_section(
            effective_heading,
            section_text,
            max_tokens=max_chunk_tokens,
            overlap_tokens=overlap_tokens,
        )
        for sub in subchunks:
            chunks.append(
                ParsedObsidianChunk(
                    chunk_index=chunk_idx,
                    heading_path=effective_heading,
                    content=sub,
                    token_count=estimate_tokens(sub),
                )
            )
            chunk_idx += 1

    if not chunks:
        fallback_text = body.strip() or title
        chunks.append(
            ParsedObsidianChunk(
                chunk_index=0,
                heading_path=title,
                content=fallback_text,
                token_count=estimate_tokens(fallback_text),
            )
        )

    word_count = len(re.findall(r"\S+", body))
    return ParsedObsidianNote(
        rel_path=normalized_rel,
        title=title,
        frontmatter=frontmatter,
        tags=tags,
        outgoing_links=outgoing_links,
        sections=section_names,
        content_hash=content_hash,
        word_count=word_count,
        chunks=chunks,
        raw_text=raw_text,
    )
