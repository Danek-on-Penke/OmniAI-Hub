# ruff: noqa: RUF001
"""Unit tests for Stage 5A pipeline registry, offline generators, quality gates, and ArtifactStore."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import ArtifactSaveToObsidianRequest, ArtifactType
from app.core.security import PathSecurityError, SecretRedactor, SecretVault
from app.memory.obsidian_indexer import ObsidianIndexerService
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
from app.pipelines.registry import PipelineInputError, PipelineNotFoundError, PipelineRegistry


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def test_pipeline_registry_loads_manifests_aliases_and_validates_inputs() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    registry = PipelineRegistry(repo_root=repo_root)

    slides = registry.get_manifest("presentations_builder")
    assert slides.pipeline_id == "slides_deck"
    assert "presentations_builder" in slides.aliases

    normalized = registry.validate_and_normalize_inputs(slides, {"topic": "Локальные агенты"})
    assert normalized["slides_count"] == 5
    assert normalized["theme"] == "dark-cyber"

    with pytest.raises(PipelineInputError):
        registry.validate_and_normalize_inputs(slides, {})

    with pytest.raises(PipelineNotFoundError):
        registry.get_manifest("nonexistent_pipeline")


def test_offline_media_generators_and_quality_gates() -> None:
    norm = normalize_tts_text("В 2026 г. рост составил 15% через API.", language="ru")
    assert "2026 года" in norm
    assert "15 процентов" in norm
    assert "эй-пи-ай" in norm

    chunks = split_semantic_chunks("Первое предложение. Второе предложение! Третье?", max_chars=30)
    assert len(chunks) >= 2

    wav_bytes, wav_meta = generate_valid_wav_bytes(norm, mode="tts", speed=1.0)
    assert wav_bytes[:4] == b"RIFF"
    assert wav_meta["duration_sec"] > 0.5
    ok_audio, info = verify_audio_integrity(wav_bytes)
    assert ok_audio is True
    assert info["peak_dbfs"] < -0.5

    bad_ok, _ = verify_audio_integrity(b"not-a-wav")
    assert bad_ok is False

    slides = [
        {"title": "Слайд 1", "bullets": ["Тезис А", "Тезис Б"], "speaker_notes": "Заметка 1"},
        {"title": "Слайд 2", "bullets": ["Тезис В"], "speaker_notes": "Заметка 2"},
        {"title": "Слайд 3", "bullets": ["Итог"], "speaker_notes": "Заметка 3"},
    ]
    pdf_bytes = generate_valid_pdf_bytes("OmniAI Demo", slides)
    ok_pdf, pages = verify_pdf_page_count(pdf_bytes, 3)
    assert ok_pdf is True
    assert pages == 3

    html_doc = render_slides_html(
        title="OmniAI Demo",
        audience="Engineers",
        theme="dark-cyber",
        slides=slides,
    )
    assert "<!doctype html>" in html_doc.lower()
    assert "Слайд 1" in html_doc

    svg_doc = render_storyboard_svg(
        concept="Cyber Lab",
        style="cinematic-noir",
        aspect_ratio="16:9",
        scenes=[{"title": "Intro", "shot": "Wide", "visual_prompt": "Neon desk"}],
    )
    assert "<svg " in svg_doc
    assert "SCENE 1" in svg_doc

    score_bad, hits_bad = evaluate_anti_cliche("В современном мире это играет ключевую роль.")
    assert score_bad < 0.8
    assert len(hits_bad) == 2

    score_good, hits_good = evaluate_anti_cliche("Чёткий инженерный разбор без воды.")
    assert score_good == 1.0
    assert hits_good == []


@pytest.mark.asyncio
async def test_artifact_store_persistence_pinning_and_win32_path_guards(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    settings = load_settings(
        argv=["--data-dir", str(tmp_path / "hub"), "--obsidian-vault", str(vault_dir)],
        environ={},
    )
    settings.ensure_directories()

    redactor = SecretRedactor()
    db = DatabaseManager(
        db_path=settings.effective_db_path,
        schema_sql_path=settings.repo_root / "schemas" / "database.sql",
    )
    await db.initialize()
    audit = AuditLogger(db=db, redactor=redactor)
    obsidian = ObsidianIndexerService(db=db, settings=settings, audit=audit)

    # Seed parent pipeline_run row to satisfy FK
    conn = await db.open_connection()
    try:
        await conn.execute(
            "INSERT INTO pipeline_runs (id, pipeline_id, status) VALUES ('run-1', 'slides_deck', 'COMPLETED');"
        )
        await conn.commit()
    finally:
        await conn.close()

    store = ArtifactStoreService(
        db=db,
        audit=audit,
        artifacts_dir=settings.effective_artifacts_dir,
        obsidian_indexer=obsidian,
    )

    payload = b"# Hello Slides\n\nContent"
    art = await store.save_artifact_bytes(
        pipeline_run_id="run-1",
        project_id=None,
        artifact_type=ArtifactType.MARKDOWN,
        mime_type="text/markdown; charset=utf-8",
        filename="../evil:stream.md",
        data=payload,
        metadata={"author": "test"},
    )
    assert art.sha256 == hashlib.sha256(payload).hexdigest()
    assert art.size_bytes == len(payload)
    assert art.pinned is False
    assert art.expires_at is not None

    # Resolve download verifies file stays inside artifacts_dir
    _, resolved = await store.resolve_artifact_path(art.id)
    assert resolved.is_file()
    assert resolved.resolve().is_relative_to(settings.effective_artifacts_dir.resolve())

    # Pinning clears expires_at
    pinned_art = await store.set_pinned(art.id, True)
    assert pinned_art is not None
    assert pinned_art.pinned is True
    assert pinned_art.expires_at is None

    # Obsidian export blocks Win32 path traversal & ADS
    with pytest.raises(PathSecurityError):
        await store.save_to_obsidian(
            art.id,
            ArtifactSaveToObsidianRequest(rel_path="../../outside.md"),
        )
    with pytest.raises(PathSecurityError):
        await store.save_to_obsidian(
            art.id,
            ArtifactSaveToObsidianRequest(rel_path="CON.md"),
        )

    exported = await store.save_to_obsidian(
        art.id,
        ArtifactSaveToObsidianRequest(folder="Inbox/Slides", title="Demo Deck", tags=["slides"]),
    )
    assert exported.indexed is True
    assert exported.rel_path.startswith("Inbox/Slides/")
    assert (vault_dir / exported.rel_path).is_file()

    # Audio path resolver also enforces SafePathResolver
    adapter_hub = PipelineAdapterHub(
        vault=SecretVault(redactor=redactor, backend=InMemoryKeyring()),
        artifacts_dir=settings.effective_artifacts_dir,
    )
    with pytest.raises(PathSecurityError):
        adapter_hub.resolve_safe_audio_input(audio_path="../../secret.wav")
    with pytest.raises(PathSecurityError):
        adapter_hub.resolve_safe_audio_input(audio_path=r"C:\Windows\System32\drivers\etc\hosts")
