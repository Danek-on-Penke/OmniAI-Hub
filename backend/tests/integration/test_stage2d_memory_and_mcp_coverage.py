"""Stage 2D supplemental coverage: Windows watchdog burst/move debounce, Cyrillic FTS5+RRF, fts_only, and stdio MCP."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from mcp.client.stdio import get_default_environment, stdio_client

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import ChatPromptRequest, ObsidianEmbeddingMode, ProjectCreateRequest
from app.core.security import PathSecurityError, SecretRedactor
from app.core.yaml_loader import load_routing_matrix_config
from app.main import create_app
from app.memory.context_builder import ContextBuilder
from app.memory.obsidian_indexer import ObsidianIndexerService
from app.memory.obsidian_parser import parse_obsidian_markdown
from app.memory.obsidian_search import RRF_K, ObsidianSearchService
from app.projects.project_service import ProjectService
from app.router.stage1_router import heuristic_classify_prompt
from app.skills.skill_loader import SkillLoaderService
from mcp import ClientSession, StdioServerParameters


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


@contextmanager
def _running_uvicorn(app: object, host: str, port: int) -> Iterator[str]:
    config = uvicorn.Config(app=app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://{host}:{port}"
    deadline = time.monotonic() + 15.0
    ready = False
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{base_url}/api/v1/health", timeout=0.5, trust_env=False)
            if resp.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.05)

    if not ready:
        server.should_exit = True
        thread.join(timeout=3.0)
        raise RuntimeError(f"Live uvicorn failed to start on {base_url}")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_cyrillic_crlf_chunking_section_extract_pure_russian_bm25_rrf_and_fts_only(
    tmp_path: Path,
) -> None:
    # 1. CRLF Cyrillic parsing & exact section extraction
    raw_crlf = (
        "---\r\n"
        "title: Контракт Памяти\r\n"
        "tags:\r\n"
        "  - кириллица\r\n"
        "  - индексатор\r\n"
        "---\r\n\r\n"
        "# Контракт Памяти\r\n\r\n"
        "Обзорный текст про [[Связанная Заметка#Секция|ссылка]].\r\n\r\n"
        "## Нейронный Поиск\r\n\r\n"
        "Кристаллический лексикографический алгоритм балансирует точность поиска.\r\n\r\n"
        "### Вторичный Абзац\r\n\r\n"
        "Подробности настройки порога #порог_ранга.\r\n"
    )
    parsed = parse_obsidian_markdown(rel_path="память/контракт.md", raw_text=raw_crlf)
    assert parsed.title == "Контракт Памяти"
    assert set(parsed.tags) == {"кириллица", "индексатор", "порог_ранга"}
    assert parsed.outgoing_links == ["Связанная Заметка#Секция"]
    assert len(parsed.chunks) == 3

    # 2. Pure Cyrillic BM25, exact RRF score formula, folder/tag filters, and fts_only fallback
    vault_dir = tmp_path / "vault"
    (vault_dir / "Архитектура").mkdir(parents=True)
    (vault_dir / "Архитектура" / "память.md").write_text(raw_crlf, encoding="utf-8")
    (vault_dir / "Архитектура" / "другая.md").write_text(
        "---\ntitle: Прочее\ntags: [прочее]\n---\n\n# Прочее\n\nЗаметка про кулинарию и десерты.\n",  # noqa: RUF001
        encoding="utf-8",
    )

    data_dir = tmp_path / "hub_data"
    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_cfg = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={
                "vault_path": str(vault_dir),
                "embedding_mode": "local_deterministic",
                "auto_reindex": True,
            },
        )
        assert r_cfg.status_code == 200

        # Pure Russian BM25 query without any ASCII words
        r_fts = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={
                "query": "кристаллический лексикографический алгоритм",
                "tags": ["кириллица"],
                "folder": "Архитектура",
                "mode": "fts",
                "limit": 5,
            },
        )
        assert r_fts.status_code == 200
        fts_data = r_fts.json()
        assert fts_data["mode_used"] == "fts_only"
        assert fts_data["total_hits"] >= 1
        assert "Контракт Памяти#Контракт Памяти > Нейронный Поиск" in fts_data["chunks"][0]["citation"]

        # Section extraction endpoint verification
        r_sec = client.get(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            params={"rel_path": "Архитектура/память.md", "section": "Нейронный Поиск"},
        )
        assert r_sec.status_code == 200
        assert "Кристаллический лексикографический алгоритм" in r_sec.json()["content"]

        # Hybrid RRF verifies exact RRF formula against FTS + vec ranks
        r_hyb = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={
                "query": "кристаллический лексикографический алгоритм",
                "mode": "hybrid",
                "limit": 5,
            },
        )
        assert r_hyb.status_code == 200
        hyb_data = r_hyb.json()
        assert hyb_data["mode_used"] == "hybrid_rrf"
        top = hyb_data["chunks"][0]
        assert top["fts_rank"] == 1
        assert top["vec_rank"] is not None
        expected_rrf = round((1.0 / (RRF_K + top["fts_rank"])) + (1.0 / (RRF_K + top["vec_rank"])), 6)
        assert top["rrf_score"] == pytest.approx(expected_rrf, abs=1e-6)

        # Switching to fts_only mode cleanly falls back to BM25
        r_fts_cfg = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={
                "vault_path": str(vault_dir),
                "embedding_mode": ObsidianEmbeddingMode.FTS_ONLY.value,
                "auto_reindex": True,
            },
        )
        assert r_fts_cfg.status_code == 200
        r_hyb_fallback = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={"query": "кристаллический алгоритм", "mode": "hybrid", "limit": 5},
        )
        assert r_hyb_fallback.status_code == 200
        assert r_hyb_fallback.json()["mode_used"] == "fts_only"
        assert r_hyb_fallback.json()["chunks"][0]["vec_rank"] is None


@pytest.mark.asyncio
async def test_watchdog_windows_burst_debounce_ignore_tmp_and_rename(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True)
    (vault_dir / ".obsidian").mkdir()

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--obsidian-vault", str(vault_dir)],
        environ={},
    )
    settings.ensure_directories()
    db = DatabaseManager(
        db_path=settings.effective_db_path,
        schema_sql_path=settings.repo_root / "schemas" / "database.sql",
    )
    await db.initialize()
    redactor = SecretRedactor()
    audit = AuditLogger(db=db, redactor=redactor)

    # Default Windows debounce contract is 750ms
    default_idx = ObsidianIndexerService(db=db, settings=settings, audit=audit)
    assert default_idx._debounce_sec == pytest.approx(0.75)

    # Burst debounce & move verification using short debounce for deterministic speed
    events_emitted: list[str] = []

    async def _capture_ws(_dir, _evt, payload: dict[str, object]) -> None:
        events_emitted.append(str(payload.get("sync_status")))

    indexer = ObsidianIndexerService(
        db=db,
        settings=settings,
        audit=audit,
        ws_emit=_capture_ws,
        debounce_sec=0.15,
    )
    search_svc = ObsidianSearchService(db=db, indexer=indexer)
    await indexer.reindex_all(full=True)
    await indexer.start_watcher()

    try:
        target = vault_dir / "burst_note.md"
        for i in range(1, 5):
            target.write_text(
                f"# Пакетное редактирование\n\nМаркер версии BURST_REVISION_{i}.\n",  # noqa: RUF001
                encoding="utf-8",
            )
            await asyncio.sleep(0.02)

        # Ignored temporary & hidden Obsidian files
        (vault_dir / "atomic_save.md.tmp").write_text("IGNORED_TMP_MARKER_99", encoding="utf-8")
        (vault_dir / ".obsidian" / "scratch.md").write_text("IGNORED_HIDDEN_MARKER_99", encoding="utf-8")

        # Wait past debounce window and confirm only BURST_REVISION_4 is indexed
        found_v4 = False
        for _ in range(40):
            res = await search_svc.search(query="BURST_REVISION_4", mode="fts", limit=5)
            if res.total_hits >= 1:
                found_v4 = True
                break
            await asyncio.sleep(0.05)
        assert found_v4 is True

        stale_v1 = await search_svc.search(query="BURST_REVISION_1", mode="fts", limit=5)
        assert stale_v1.total_hits == 0
        tmp_hit = await search_svc.search(query="IGNORED_TMP_MARKER_99", mode="fts", limit=5)
        assert tmp_hit.total_hits == 0

        # Test Windows file move / rename via watchdog on_moved
        moved_dir = vault_dir / "renamed"
        moved_dir.mkdir()
        moved_target = moved_dir / "final_note.md"
        target.replace(moved_target)

        moved_ok = False
        for _ in range(40):
            res_new = await search_svc.search(query="BURST_REVISION_4", mode="fts", limit=5)
            if res_new.total_hits == 1 and res_new.chunks[0].rel_path == "renamed/final_note.md":
                moved_ok = True
                break
            await asyncio.sleep(0.05)
        assert moved_ok is True
    finally:
        await indexer.stop_watcher()

    conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        rows = conn.execute("SELECT rel_path FROM obsidian_notes;").fetchall()
        assert [r[0] for r in rows] == ["renamed/final_note.md"]
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_stdio_mcp_calls_all_core_stage2_tools_and_enforces_path_security(
    tmp_path: Path,
) -> None:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True)
    (vault_dir / "note.md").write_text("# Память MCP\n\nМаркер STDIO_MCP_NOTE_2D.\n", encoding="utf-8")  # noqa: RUF001

    project_dir = tmp_path / "repo"
    (project_dir / "app").mkdir(parents=True)
    (project_dir / "AGENTS.md").write_text("# Контракт\nSTDIO_PROJECT_AGENTS_2D\n", encoding="utf-8")
    (project_dir / "app" / "core.py").write_text("VALUE = 'STDIO_FILE_CONTENT_2D'\n", encoding="utf-8")

    skills_dir = tmp_path / "skills"
    (skills_dir / "_template").mkdir(parents=True)
    (skills_dir / "_template" / "SKILL.md").write_text("---\nname: t\ndescription: d\n---\n", encoding="utf-8")
    (skills_dir / "stdio-skill" / "references").mkdir(parents=True)
    (skills_dir / "stdio-skill" / "SKILL.md").write_text(
        "---\nname: stdio-skill\ndescription: Тест\nversion: 1.0.0\ncategories: [5]\n---\n\nSTDIO_SKILL_BODY_2D\n",
        encoding="utf-8",
    )
    (skills_dir / "stdio-skill" / "references" / "ref.md").write_text("STDIO_SKILL_REF_2D", encoding="utf-8")

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--host", "127.0.0.1", "--port", str(port), "--mode", "dev", "--obsidian-vault", str(vault_dir)],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        skills_dir_override=skills_dir,
    )
    auth_headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    with _running_uvicorn(app, "127.0.0.1", port) as base_url:
        assert (
            httpx.post(
                f"{base_url}/api/v1/memory/obsidian/reindex",
                headers=auth_headers,
                json={"full": True},
                trust_env=False,
            ).status_code
            == 202
        )
        proj = httpx.post(
            f"{base_url}/api/v1/projects",
            headers=auth_headers,
            json={"name": "StdioRepo", "root_path": str(project_dir)},
            trust_env=False,
        ).json()
        httpx.post(
            f"{base_url}/api/v1/projects/{proj['id']}/activate",
            headers=auth_headers,
            trust_env=False,
        )

        backend_root = Path(__file__).resolve().parents[2]
        stdio_env = dict(get_default_environment())
        stdio_env["PYTHONUTF8"] = "1"
        stdio_env["PYTHONIOENCODING"] = "utf-8"
        stdio_env["PYTHONPATH"] = str(backend_root)

        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp.stdio_server", "--hub-url", f"{base_url}/mcp", "--token", settings.boot_session_token],
            env=stdio_env,
            cwd=str(backend_root),
            encoding="utf-8",
        )
        async with stdio_client(params) as (s_read, s_write), ClientSession(s_read, s_write) as sess:
            await sess.initialize()

            r_obs = await sess.call_tool("obsidian_search", {"query": "STDIO_MCP_NOTE_2D"})
            assert r_obs.is_error is False
            assert "STDIO_MCP_NOTE_2D" in str(r_obs.content)

            r_ctx = await sess.call_tool("project_context_get", {})
            assert r_ctx.is_error is False
            assert "STDIO_PROJECT_AGENTS_2D" in str(r_ctx.content)

            r_file = await sess.call_tool("project_file_read", {"path": "app/core.py"})
            assert r_file.is_error is False
            assert "STDIO_FILE_CONTENT_2D" in str(r_file.content)

            r_file_bad = await sess.call_tool("project_file_read", {"path": "app/core.py:ads_stream"})
            assert r_file_bad.is_error is True
            assert "PATH_SECURITY_ERROR" in str(r_file_bad.content)

            r_sk_list = await sess.call_tool("skills_list", {})
            assert r_sk_list.is_error is False
            assert "stdio-skill" in str(r_sk_list.content)
            assert "STDIO_SKILL_BODY_2D" not in str(r_sk_list.content)

            r_sk_get = await sess.call_tool(
                "skills_get",
                {"skill_name": "stdio-skill", "reference_path": "ref.md"},
            )
            assert r_sk_get.is_error is False
            assert "STDIO_SKILL_BODY_2D" in str(r_sk_get.content)
            assert "STDIO_SKILL_REF_2D" in str(r_sk_get.content)


@pytest.mark.asyncio
async def test_context_builder_security_and_triage_schema_validation(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    schema = json.loads((repo_root / "schemas" / "triage-output.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    settings = load_settings(argv=["--data-dir", str(tmp_path / "data")], environ={})
    settings.ensure_directories()
    matrix = load_routing_matrix_config(settings)

    for sample_prompt in (
        "Объясни теорему Байеса и формулу",
        "Сделай SQL анализ CSV таблицы",
        "Исправь bug в Python FastAPI коде",
        "Переведи статью на русский язык",
        "Найди в интернете актуальные источники",
    ):
        triage, _rule = heuristic_classify_prompt(sample_prompt, matrix)
        validator.validate(triage.model_dump(mode="json"))

    db = DatabaseManager(
        db_path=settings.effective_db_path,
        schema_sql_path=settings.repo_root / "schemas" / "database.sql",
    )
    await db.initialize()
    redactor = SecretRedactor()
    audit = AuditLogger(db=db, redactor=redactor)
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    (proj_dir / "AGENTS.md").write_text("# Contract\n", encoding="utf-8")

    proj_svc = ProjectService(db=db, repo_root=settings.repo_root)
    proj = await proj_svc.create_project(ProjectCreateRequest(name="SafeProj", root_path=str(proj_dir)))
    await proj_svc.activate_project(proj.id)

    skill_loader = SkillLoaderService(db=db, repo_root=settings.repo_root, workspace_skills_dir=tmp_path / "no_skills", scan_global=False)
    indexer = ObsidianIndexerService(db=db, settings=settings, audit=audit)
    search_svc = ObsidianSearchService(db=db, indexer=indexer)
    ctx_builder = ContextBuilder(
        project_service=proj_svc,
        skill_loader=skill_loader,
        obsidian_search=search_svc,
        redactor=SecretRedactor(),
    )

    triage, _ = heuristic_classify_prompt("Проверь код", matrix)
    for bad_ref in ("CON", "../secret.txt", "README.md:hidden"):
        with pytest.raises(PathSecurityError):
            await ctx_builder.build(
                request=ChatPromptRequest(
                    project_id=proj.id,
                    prompt="check file",
                    mentioned_files=[bad_ref],
                    mentioned_skills=["nonexistent-skill"],
                ),
                triage=triage,
            )
