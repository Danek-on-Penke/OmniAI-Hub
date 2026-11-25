"""Unit tests for SkillsLoaderService (3-phase Progressive Disclosure and validation)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.database import DatabaseManager
from app.core.security import PathSecurityError
from app.skills.skill_loader import SkillLoaderService, SkillValidationError


@pytest.mark.asyncio
async def test_skills_progressive_disclosure_and_safe_references(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    (skills_root / "_template").mkdir()
    (skills_root / "_template" / "SKILL.md").write_text(
        "---\nname: template-skill-name\ndescription: Template\n---\nBody",
        encoding="utf-8",
    )

    sample_dir = skills_root / "author-style"
    (sample_dir / "references").mkdir(parents=True)
    (sample_dir / "scripts").mkdir(parents=True)
    (sample_dir / "SKILL.md").write_text(
        """---
name: author-style
description: Пишет тексты в личном стиле автора.
version: 1.2.0
categories: [3]
triggers: ["авторский текст", "стиль"]
is_meta_skill: false
composed_skills: []
---

# Инструкция

SECRET_MARKER_ONLY_IN_BODY
""",
        encoding="utf-8",
    )
    (sample_dir / "references" / "tone.md").write_text("Спокойный инженерный тон.", encoding="utf-8")
    (sample_dir / "scripts" / "check.py").write_text("print('ok')\n", encoding="utf-8")

    settings = load_settings(argv=["--data-dir", str(data_dir)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(
        db_path=settings.effective_db_path,
        schema_sql_path=settings.repo_root / "schemas" / "database.sql",
    )
    await db.initialize()

    loader = SkillLoaderService(
        db=db,
        repo_root=settings.repo_root,
        workspace_skills_dir=skills_root,
        scan_global=False,
    )

    # Phase 1: Discovery returns headers only (no _template, no body)
    headers = await loader.sync_and_list_headers()
    assert [h.name for h in headers] == ["author-style"]
    assert headers[0].has_references is True
    assert headers[0].has_scripts is True
    assert "SECRET_MARKER_ONLY_IN_BODY" not in headers[0].model_dump_json()

    # Phase 2: Activation loads full body and reference/script listings
    detail = await loader.load_skill("author-style")
    assert detail is not None
    assert "SECRET_MARKER_ONLY_IN_BODY" in detail.body
    assert detail.references == ["tone.md"]
    assert detail.scripts == ["check.py"]

    # Phase 3: Lazy reference reading enforced by SafePathResolver
    ref_text = loader.read_reference("author-style", "tone.md")
    assert "Спокойный инженерный тон" in ref_text
    with pytest.raises(PathSecurityError):
        loader.read_reference("author-style", "../SKILL.md")
    with pytest.raises(PathSecurityError):
        loader.read_reference("author-style", "tone.md:hidden")

    # Create & validate skill
    created = await loader.create_skill(
        name="rag-reviewer",
        description="Проверяет качество ответов RAG.",
        categories=[2, 7],
        triggers=["rag", "review"],
    )
    assert created.header.name == "rag-reviewer"

    with pytest.raises(SkillValidationError):
        await loader.create_skill(name="Invalid_Name", description="bad")
    with pytest.raises(SkillValidationError):
        await loader.put_skill(
            skill_name="rag-reviewer",
            markdown_content="---\nname: other-name\ndescription: mismatch\n---\nHi",
        )


@pytest.mark.asyncio
async def test_workspace_repository_skills_parse_cleanly(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path / "data")], environ={})
    settings.ensure_directories()
    db = DatabaseManager(
        db_path=settings.effective_db_path,
        schema_sql_path=settings.repo_root / "schemas" / "database.sql",
    )
    await db.initialize()
    loader = SkillLoaderService(db=db, repo_root=settings.repo_root, scan_global=False)
    headers = await loader.sync_and_list_headers()
    names = {h.name for h in headers}
    assert "meta-feature-delivery" in names
    detail = await loader.load_skill("meta-feature-delivery")
    assert detail is not None
    assert "Zero-Collision" in detail.body
