"""Progressive Disclosure Skills Engine for .agents/skills/**/SKILL.md."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import yaml

from app.core.database import DatabaseManager
from app.core.models import SkillDetail, SkillHeader, utc_now_iso
from app.core.security import WIN32_RESERVED_NAMES, PathSecurityError, SafePathResolver

_FRONTMATTER_RE = re.compile(r"\A\ufeff?---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_KEBAB_CASE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
logger = logging.getLogger("omniai.skills.loader")


class SkillValidationError(ValueError):
    """Raised when a skill slug or SKILL.md YAML frontmatter fails contract checks."""


class SkillConflictError(ValueError):
    """Raised when attempting to create a skill that already exists."""


@dataclass(slots=True)
class _DiscoveredSkill:
    header: SkillHeader
    skill_dir: Path
    skill_md_path: Path
    content_hash: str


def validate_skill_slug(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise SkillValidationError("Skill name cannot be empty.")
    if cleaned.startswith("_") or cleaned in {"template", "_template"}:
        raise SkillValidationError(f"Skill name {cleaned!r} is reserved.")
    if cleaned.upper() in WIN32_RESERVED_NAMES:
        raise SkillValidationError(f"Skill name {cleaned!r} is a reserved Win32 device name.")
    if not _KEBAB_CASE_RE.match(cleaned):
        raise SkillValidationError(
            f"Skill name {cleaned!r} must be kebab-case (lowercase letters, digits, hyphens)."
        )
    return cleaned


def parse_skill_markdown(
    markdown_content: str,
    *,
    expected_name: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Parse and validate SKILL.md YAML frontmatter and markdown body."""
    match = _FRONTMATTER_RE.match(markdown_content)
    if not match:
        raise SkillValidationError(
            "SKILL.md must begin with valid YAML frontmatter delimited by '---'."
        )
    try:
        parsed = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise SkillValidationError(f"Invalid YAML frontmatter: {exc}") from exc

    if not isinstance(parsed, dict):
        raise SkillValidationError("SKILL.md YAML frontmatter must be a mapping.")

    raw_name = parsed.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise SkillValidationError("YAML frontmatter 'name' must be a non-empty string.")
    slug = validate_skill_slug(raw_name)
    if expected_name is not None and slug != expected_name:
        raise SkillValidationError(
            f"Frontmatter 'name' ({slug!r}) must match skill directory name ({expected_name!r})."
        )

    raw_desc = parsed.get("description")
    if not isinstance(raw_desc, str) or not raw_desc.strip():
        raise SkillValidationError("YAML frontmatter 'description' must be a non-empty string.")

    raw_cats = parsed.get("categories", [1])
    if not isinstance(raw_cats, list):
        raise SkillValidationError("YAML frontmatter 'categories' must be a list of integers 1..25.")
    for cat in raw_cats:
        if not isinstance(cat, int) or isinstance(cat, bool) or not (1 <= cat <= 25):
            raise SkillValidationError(f"Invalid category id {cat!r}; expected integer 1..25.")

    body = markdown_content[match.end() :].lstrip("\r\n")
    return {str(k): v for k, v in parsed.items()}, body


def _str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _list_subdir_files(skill_dir: Path, subdir_name: str) -> list[str]:
    sub_root = skill_dir / subdir_name
    if not sub_root.is_dir():
        return []
    try:
        resolver = SafePathResolver(base_dir=sub_root)
    except Exception:
        return []
    files: list[str] = []
    for item in sorted(sub_root.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(sub_root).as_posix()
        try:
            resolver.resolve(rel, must_exist=True)
        except (PathSecurityError, FileNotFoundError):
            continue
        files.append(rel)
    return files


class SkillLoaderService:
    """Scans .agents/skills/, caches headers in SQLite, and lazily loads full bodies/references."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        repo_root: Path,
        workspace_skills_dir: Path | None = None,
        global_skills_dir: Path | None = None,
        scan_global: bool = True,
    ) -> None:
        self._db = db
        self._repo_root = repo_root
        self._workspace_overridden = workspace_skills_dir is not None
        self._workspace_skills_dir = (
            workspace_skills_dir if workspace_skills_dir is not None else (repo_root / ".agents" / "skills")
        )
        self._global_skills_dir = (
            global_skills_dir
            if global_skills_dir is not None
            else (Path.home() / ".agents" / "skills" if scan_global else None)
        )
        self._active_project_root: Path | None = None

    def set_active_project_root(self, project_root: Path | None) -> None:
        self._active_project_root = project_root

    def _scan_roots(self) -> list[tuple[Literal["workspace", "project", "global"], Path]]:
        roots: list[tuple[Literal["workspace", "project", "global"], Path]] = [
            ("workspace", self._workspace_skills_dir),
        ]
        if self._active_project_root is not None:
            resolved_active = self._active_project_root.resolve(strict=False)
            resolved_repo = self._repo_root.resolve(strict=False)
            proj_skills = self._active_project_root / ".agents" / "skills"
            if proj_skills.resolve(strict=False) != self._workspace_skills_dir.resolve(strict=False) and not (
                self._workspace_overridden and resolved_active == resolved_repo
            ):
                roots.append(("project", proj_skills))
        if (
            self._global_skills_dir is not None
            and self._global_skills_dir.resolve(strict=False)
            != self._workspace_skills_dir.resolve(strict=False)
        ):
            roots.append(("global", self._global_skills_dir))
        return roots

    def _discover_all(self) -> dict[str, _DiscoveredSkill]:
        discovered: dict[str, _DiscoveredSkill] = {}
        # Scan in priority order: global first, then workspace, then project so workspace/project overrides
        ordered = list(reversed(self._scan_roots()))
        for source, root_dir in ordered:
            if not root_dir.is_dir():
                continue
            try:
                root_resolver = SafePathResolver(base_dir=root_dir)
            except Exception:
                continue

            for child in sorted(root_dir.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.name.startswith((".", "_")):
                    continue
                skill_md = child / "SKILL.md"
                if not skill_md.is_file():
                    continue
                try:
                    rel_md = f"{child.name}/SKILL.md"
                    safe_md = root_resolver.resolve(rel_md, must_exist=True)
                    raw_text = safe_md.read_text(encoding="utf-8", errors="replace")
                    fm, _body = parse_skill_markdown(raw_text, expected_name=child.name)
                except (PathSecurityError, FileNotFoundError, SkillValidationError) as exc:
                    logger.warning("Skipping invalid skill %s: %s", child.name, exc)
                    continue

                slug = str(fm["name"]).strip()
                content_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
                refs = _list_subdir_files(child, "references")
                scripts = _list_subdir_files(child, "scripts")
                header = SkillHeader(
                    id=slug,
                    name=slug,
                    description=str(fm["description"]).strip(),
                    version=str(fm.get("version", "1.0.0")),
                    file_path=str(safe_md),
                    source=source,
                    categories=[int(c) for c in fm.get("categories", [1])],
                    triggers=_str_list(fm.get("triggers")),
                    is_meta_skill=bool(fm.get("is_meta_skill", False)),
                    composed_skills=_str_list(fm.get("composed_skills")),
                    required_contours=_str_list(fm.get("required_contours")),
                    required_mcp_tools=_str_list(fm.get("required_mcp_tools")),
                    has_references=len(refs) > 0,
                    has_scripts=len(scripts) > 0,
                    enabled=True,
                )
                discovered[slug] = _DiscoveredSkill(
                    header=header,
                    skill_dir=child,
                    skill_md_path=safe_md,
                    content_hash=content_hash,
                )
        return discovered

    async def sync_and_list_headers(self) -> list[SkillHeader]:
        """Phase 1 Progressive Disclosure: discover and return ONLY YAML headers."""
        discovered = self._discover_all()
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            cur = await conn.execute("SELECT name, enabled FROM skills;")
            enabled_map = {str(r["name"]): bool(r["enabled"]) for r in await cur.fetchall()}
            await cur.close()

            existing_names = set(enabled_map.keys())
            current_names = set(discovered.keys())
            for stale_name in existing_names - current_names:
                await conn.execute("DELETE FROM skills WHERE name = ?;", (stale_name,))

            for slug, item in discovered.items():
                hdr = item.header
                is_enabled = enabled_map.get(slug, True)
                hdr.enabled = is_enabled
                await conn.execute(
                    """
                    INSERT INTO skills (
                        id, name, description, version, file_path, categories_json,
                        triggers_json, is_meta_skill, composed_skills_json,
                        content_hash, enabled, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        description = excluded.description,
                        version = excluded.version,
                        file_path = excluded.file_path,
                        categories_json = excluded.categories_json,
                        triggers_json = excluded.triggers_json,
                        is_meta_skill = excluded.is_meta_skill,
                        composed_skills_json = excluded.composed_skills_json,
                        content_hash = excluded.content_hash,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        uuid4().hex,
                        hdr.name,
                        hdr.description,
                        hdr.version,
                        hdr.file_path,
                        json.dumps(hdr.categories),
                        json.dumps(hdr.triggers, ensure_ascii=False),
                        1 if hdr.is_meta_skill else 0,
                        json.dumps(hdr.composed_skills, ensure_ascii=False),
                        item.content_hash,
                        1 if is_enabled else 0,
                        now,
                    ),
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()

        return sorted(
            [item.header for item in discovered.values()],
            key=lambda h: h.name,
        )

    async def load_skill(self, skill_name: str) -> SkillDetail | None:
        """Phase 2 Progressive Disclosure: return full SKILL.md + references/scripts listing."""
        slug = validate_skill_slug(skill_name)
        await self.sync_and_list_headers()
        discovered = self._discover_all()
        item = discovered.get(slug)
        if item is None:
            return None

        raw_text = item.skill_md_path.read_text(encoding="utf-8", errors="replace")
        _fm, body = parse_skill_markdown(raw_text, expected_name=slug)
        refs = _list_subdir_files(item.skill_dir, "references")
        scripts = _list_subdir_files(item.skill_dir, "scripts")
        resources = _list_subdir_files(item.skill_dir, "resources")

        return SkillDetail(
            header=item.header,
            markdown_content=raw_text,
            body=body,
            references=refs,
            scripts=scripts,
            resources=resources,
        )

    def read_reference(self, skill_name: str, rel_path: str) -> str:
        """Phase 3 Progressive Disclosure: safely read a file inside <skill>/references/."""
        slug = validate_skill_slug(skill_name)
        discovered = self._discover_all()
        item = discovered.get(slug)
        if item is None:
            raise FileNotFoundError(f"Skill {slug!r} not found.")
        refs_dir = item.skill_dir / "references"
        if not refs_dir.is_dir():
            raise FileNotFoundError(f"Skill {slug!r} has no references/ directory.")
        resolver = SafePathResolver(base_dir=refs_dir)
        safe_ref = resolver.resolve(rel_path, must_exist=True)
        if not safe_ref.is_file():
            raise FileNotFoundError(f"Reference {rel_path!r} is not a file.")
        return safe_ref.read_text(encoding="utf-8", errors="replace")

    def get_template_markdown(self) -> str:
        """Load the canonical _template/SKILL.md content."""
        candidates = [
            self._workspace_skills_dir / "_template" / "SKILL.md",
            self._repo_root / ".agents" / "skills" / "_template" / "SKILL.md",
        ]
        for path in candidates:
            if path.is_file():
                return path.read_text(encoding="utf-8", errors="replace")
        return (
            "---\n"
            "name: new-skill-name\n"
            "description: Краткое описание: когда и зачем применять этот скилл.\n"
            "version: 1.0.0\n"
            "categories: [1]\n"
            "triggers:\n"
            '  - "keyword"\n'
            "is_meta_skill: false\n"
            "composed_skills: []\n"
            'required_contours: ["direct_api", "local_runtime"]\n'
            "required_mcp_tools: []\n"
            "---\n\n"
            "# Инструкция скилла\n\n"
            "Опишите шаги выполнения.\n"
        )

    def _target_write_root(self) -> Path:
        root = self._workspace_skills_dir
        root.mkdir(parents=True, exist_ok=True)
        return root

    async def create_skill(
        self,
        *,
        name: str,
        description: str,
        version: str = "1.0.0",
        categories: list[int] | None = None,
        triggers: list[str] | None = None,
        markdown_content: str | None = None,
    ) -> SkillDetail:
        slug = validate_skill_slug(name)
        write_root = self._target_write_root()
        resolver = SafePathResolver(base_dir=write_root)
        skill_md_path = resolver.resolve(f"{slug}/SKILL.md", must_exist=False)
        if skill_md_path.exists():
            raise SkillConflictError(f"Skill {slug!r} already exists at {skill_md_path}.")

        if markdown_content and markdown_content.strip():
            final_md = markdown_content
            parse_skill_markdown(final_md, expected_name=slug)
        else:
            cats = categories or [1]
            trigs = triggers or []
            fm_data = {
                "name": slug,
                "description": description.strip(),
                "version": version.strip() or "1.0.0",
                "categories": cats,
                "triggers": trigs,
                "is_meta_skill": False,
                "composed_skills": [],
                "required_contours": ["direct_api", "local_runtime"],
                "required_mcp_tools": [],
            }
            fm_yaml = yaml.safe_dump(fm_data, allow_unicode=True, sort_keys=False).strip()
            final_md = (
                f"---\n{fm_yaml}\n---\n\n"
                f"# {slug}\n\n"
                f"## 1. Назначение\n{description.strip()}\n\n"
                "## 2. Пошаговый алгоритм\n"
                "1. Проанализируйте контекст и входные данные.\n"
                "2. Выполните задачу без нарушения ограничений проекта.\n"
            )
            parse_skill_markdown(final_md, expected_name=slug)

        skill_md_path.parent.mkdir(parents=True, exist_ok=True)
        skill_md_path.write_text(final_md, encoding="utf-8")

        detail = await self.load_skill(slug)
        assert detail is not None
        return detail

    async def put_skill(self, *, skill_name: str, markdown_content: str) -> SkillDetail:
        slug = validate_skill_slug(skill_name)
        parse_skill_markdown(markdown_content, expected_name=slug)

        discovered = self._discover_all()
        existing = discovered.get(slug)
        if existing is not None and existing.header.source != "global":
            root_dir = existing.skill_dir.parent
            resolver = SafePathResolver(base_dir=root_dir)
            target_path = resolver.resolve(f"{slug}/SKILL.md", must_exist=False)
        else:
            write_root = self._target_write_root()
            resolver = SafePathResolver(base_dir=write_root)
            target_path = resolver.resolve(f"{slug}/SKILL.md", must_exist=False)

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(markdown_content, encoding="utf-8")

        detail = await self.load_skill(slug)
        assert detail is not None
        return detail
