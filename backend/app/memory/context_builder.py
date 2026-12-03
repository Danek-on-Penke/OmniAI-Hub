"""Token-budgeted Context Assembler for AGENTS.md, Progressive Skills, Obsidian RAG, and @files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.core.models import ChatPromptRequest, ObsidianRefItem, TriageOutput
from app.core.security import SecretRedactor
from app.memory.embeddings import estimate_tokens
from app.memory.obsidian_search import ObsidianSearchService
from app.projects.project_service import ProjectService
from app.skills.skill_loader import SkillLoaderService, SkillValidationError

_INLINE_SKILL_RE = re.compile(r"(?:^|\s)@skill:([a-zA-Z0-9_\-]+)")
_INLINE_OBSIDIAN_RE = re.compile(r'(?:^|\s)@obsidian:(?:"([^"]+)"|\'([^\']+)\'|([^\s,;]+))')
_INLINE_FILE_RE = re.compile(r'(?:^|\s)@file:(?:"([^"]+)"|\'([^\']+)\'|([^\s,;]+))')

MAX_PROJECT_TOKENS = 900
MAX_SKILLS_TOKENS = 2000
MAX_OBSIDIAN_TOKENS = 2500
MAX_FILES_TOKENS = 2000


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def extract_inline_mentions(prompt: str) -> tuple[list[str], list[str], list[str]]:
    """Extract inline @skill:<name>, @obsidian:<ref>, and @file:<path> mentions from prompt."""
    skills = [m.group(1) for m in _INLINE_SKILL_RE.finditer(prompt)]
    obsidian_refs = [
        next(g for g in m.groups() if g is not None)
        for m in _INLINE_OBSIDIAN_RE.finditer(prompt)
    ]
    files = [
        next(g for g in m.groups() if g is not None)
        for m in _INLINE_FILE_RE.finditer(prompt)
    ]
    return (
        _dedupe_preserve_order(skills),
        _dedupe_preserve_order(obsidian_refs),
        _dedupe_preserve_order(files),
    )


def _truncate_to_token_budget(text: str, max_tokens: int) -> str:
    if estimate_tokens(text) <= max_tokens:
        return text
    max_chars = max(80, max_tokens * 4)
    return text[:max_chars].rstrip() + "\n... [truncated to token budget]"


@dataclass(slots=True)
class AssembledContext:
    project_id: str | None = None
    project_name: str | None = None
    agents_md_included: bool = False
    activated_skills: list[str] = field(default_factory=list)
    obsidian_refs: list[ObsidianRefItem] = field(default_factory=list)
    obsidian_chunks_count: int = 0
    attached_files: list[str] = field(default_factory=list)
    system_prompt: str = ""
    total_tokens_est: int = 0


class ContextBuilder:
    """Builds structured, token-budgeted system context for chat completions."""

    def __init__(
        self,
        *,
        project_service: ProjectService,
        skill_loader: SkillLoaderService,
        obsidian_search: ObsidianSearchService,
        redactor: SecretRedactor,
    ) -> None:
        self._projects = project_service
        self._skills = skill_loader
        self._obsidian = obsidian_search
        self._redactor = redactor

    async def build(
        self,
        *,
        request: ChatPromptRequest,
        triage: TriageOutput,
        conversation_project_id: str | None = None,
    ) -> AssembledContext:
        inline_skills, inline_obsidian, inline_files = extract_inline_mentions(request.prompt)
        requested_skills = _dedupe_preserve_order([*request.mentioned_skills, *inline_skills])
        requested_obsidian = _dedupe_preserve_order(
            [*request.mentioned_obsidian_notes, *inline_obsidian]
        )
        requested_files = _dedupe_preserve_order([*request.mentioned_files, *inline_files])

        # Resolve target project (explicit request -> conversation -> active workspace)
        target_project_id = request.project_id or conversation_project_id
        project = (
            await self._projects.get_project(target_project_id)
            if target_project_id
            else await self._projects.get_active_project()
        )
        if project is not None:
            self._skills.set_active_project_root(Path(project.root_path))

        sections: list[str] = []
        activated_skills: list[str] = []
        obsidian_refs: list[ObsidianRefItem] = []
        attached_files: list[str] = []
        agents_included = False

        # 1. Project AGENTS.md context (when project is explicitly targeted, files/skills attached, or coding task)
        include_agents = bool(
            project is not None
            and (
                request.project_id
                or conversation_project_id
                or requested_files
                or requested_skills
                or triage.category_id in {4, 5, 6, 7, 8, 25}
            )
        )
        if include_agents and project is not None:
            agents_res = await self._projects.read_agents_md(project.id)
            if agents_res.exists and agents_res.content.strip():
                agents_included = True
                agents_excerpt = _truncate_to_token_budget(
                    self._redactor.redact(agents_res.content.strip()),
                    MAX_PROJECT_TOKENS,
                )
                sections.append(
                    f"## [Проект: {project.name} · AGENTS.md]\n{agents_excerpt}"
                )

        # 2. Skills (Progressive Disclosure Phase 2: load full SKILL.md only for activated skills)
        candidate_skills = _dedupe_preserve_order([*requested_skills, *triage.skills])
        skill_tokens_used = 0
        for skill_name in candidate_skills:
            try:
                detail = await self._skills.load_skill(skill_name)
            except SkillValidationError:
                detail = None
            if detail is None or not detail.header.enabled:
                continue

            body_text = self._redactor.redact(detail.body.strip() or detail.markdown_content.strip())
            remaining_skill_budget = MAX_SKILLS_TOKENS - skill_tokens_used
            if remaining_skill_budget <= 80:
                break
            packed_body = _truncate_to_token_budget(body_text, remaining_skill_budget)
            skill_tokens_used += estimate_tokens(packed_body)
            activated_skills.append(detail.header.name)

            meta_note = ""
            if detail.references:
                meta_note = f"\nReferences available (lazy): {', '.join(detail.references)}"
            sections.append(
                f"## [Активированный скилл: {detail.header.name} v{detail.header.version}]\n"
                f"Описание: {detail.header.description}{meta_note}\n\n{packed_body}"
            )

        # 3. Obsidian RAG (@obsidian mentions + optional triage obsidian_queries)
        obsidian_queries = _dedupe_preserve_order([*requested_obsidian, *triage.obsidian_queries])
        seen_chunk_keys: set[tuple[str, str]] = set()
        obsidian_tokens_used = 0
        obsidian_blocks: list[str] = []

        for obs_ref in obsidian_queries:
            chunks = await self._obsidian.resolve_note_or_query_chunks(obs_ref, limit=4)
            for chunk in chunks:
                dedupe_key = (chunk.rel_path, chunk.heading_path)
                if dedupe_key in seen_chunk_keys:
                    continue
                remaining_obs_budget = MAX_OBSIDIAN_TOKENS - obsidian_tokens_used
                if remaining_obs_budget <= 60:
                    break
                packed_chunk = _truncate_to_token_budget(
                    self._redactor.redact(chunk.content.strip()),
                    remaining_obs_budget,
                )
                seen_chunk_keys.add(dedupe_key)
                obsidian_tokens_used += estimate_tokens(packed_chunk)
                compact_snippet = " ".join(packed_chunk.split())
                if len(compact_snippet) > 240:
                    compact_snippet = compact_snippet[:237].rstrip() + "…"
                obsidian_refs.append(
                    ObsidianRefItem(
                        rel_path=chunk.rel_path,
                        note_title=chunk.note_title,
                        heading_path=chunk.heading_path,
                        citation=chunk.citation,
                        rrf_score=chunk.rrf_score,
                        snippet=compact_snippet,
                    )
                )
                obsidian_blocks.append(
                    f"### Источник {chunk.citation} (file: {chunk.rel_path}, score={chunk.rrf_score:.4f})\n"
                    f"{packed_chunk}"
                )

        if obsidian_blocks:
            sections.append("## [Obsidian Память]\n" + "\n\n".join(obsidian_blocks))

        # 4. Attached project files (@file:<path>) via SafePathResolver
        if requested_files:
            if project is None:
                raise FileNotFoundError("Cannot resolve @file attachments without an active project.")
            file_tokens_used = 0
            file_blocks: list[str] = []
            for rel_file in requested_files:
                file_res = await self._projects.read_file(project.id, rel_path=rel_file)
                remaining_file_budget = MAX_FILES_TOKENS - file_tokens_used
                if remaining_file_budget <= 60:
                    break
                safe_content = _truncate_to_token_budget(
                    self._redactor.redact(file_res.content),
                    remaining_file_budget,
                )
                file_tokens_used += estimate_tokens(safe_content)
                attached_files.append(file_res.rel_path)
                file_blocks.append(
                    f"### Файл `{file_res.rel_path}` ({file_res.size_bytes} bytes)\n"
                    f"```\n{safe_content}\n```"
                )
            if file_blocks:
                sections.append("## [Прикреплённые файлы проекта]\n" + "\n\n".join(file_blocks))

        # Build final system prompt only if meaningful context was assembled
        # (Include explicit attachments, Obsidian hits, or requested skills; avoid cluttering simple Stage 1 prompts)
        has_explicit_context = bool(
            requested_skills
            or obsidian_refs
            or attached_files
            or (agents_included and (request.project_id or conversation_project_id))
        )
        system_prompt = ""
        if has_explicit_context and sections:
            system_prompt = (
                "### [OmniAI Hub Context]\n"
                "Используй приведённый локальный контекст проекта, активированных скиллов и заметок Obsidian "
                "при подготовке точного ответа и ссылайся на источники вида `[[Note#Section]]`.\n\n"
                + "\n\n".join(sections)
            )

        return AssembledContext(
            project_id=project.id if project else None,
            project_name=project.name if project else None,
            agents_md_included=agents_included,
            activated_skills=activated_skills,
            obsidian_refs=obsidian_refs,
            obsidian_chunks_count=len(obsidian_refs),
            attached_files=attached_files,
            system_prompt=system_prompt,
            total_tokens_est=estimate_tokens(system_prompt),
        )
