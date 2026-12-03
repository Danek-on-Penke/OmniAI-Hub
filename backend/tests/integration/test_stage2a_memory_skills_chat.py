"""Integration tests for Stage 2A: Obsidian RAG (FTS5+vec0+watchdog), Skills, Projects, and Chat Context."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.main import create_app


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _ws_validator() -> Draft202012Validator:
    repo_root = Path(__file__).resolve().parents[3]
    schema = json.loads((repo_root / "schemas" / "ws-events.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _create_isolated_skills_dir(root: Path) -> Path:
    skills_dir = root / "isolated_skills"
    (skills_dir / "_template").mkdir(parents=True)
    (skills_dir / "_template" / "SKILL.md").write_text(
        "---\nname: template-skill-name\ndescription: Template\n---\n# Template\n",
        encoding="utf-8",
    )
    (skills_dir / "meta-feature-delivery" / "references").mkdir(parents=True)
    (skills_dir / "meta-feature-delivery" / "SKILL.md").write_text(
        """---
name: meta-feature-delivery
description: Сквозная поставка фич в изоляции worktree.
version: 1.0.0
categories: [5, 7]
triggers: ["реализовать фичу"]
is_meta_skill: true
composed_skills: []
---

# Мета-скилл поставки

Уникальный маркер тела скилла: SKILL_BODY_CANARY_2A.
""",
        encoding="utf-8",
    )
    (skills_dir / "meta-feature-delivery" / "references" / "checklist.md").write_text(
        "Чек-лист Phase 3 Lazy Reference OK.",
        encoding="utf-8",
    )
    return skills_dir


def test_stage2a_obsidian_rag_watchdog_skills_projects_and_chat_context(tmp_path: Path) -> None:
    data_dir = tmp_path / "hub_data"
    vault_dir = tmp_path / "obsidian_vault"
    (vault_dir / "architecture").mkdir(parents=True)
    (vault_dir / ".obsidian").mkdir(parents=True)
    (vault_dir / ".trash").mkdir(parents=True)
    (vault_dir / ".obsidian" / "workspace.json").write_text('{"ignored": true}', encoding="utf-8")
    (vault_dir / ".trash" / "old.md").write_text("# Игнорируется", encoding="utf-8")

    (vault_dir / "architecture" / "gateway_rag.md").write_text(
        """---
title: Шлюз и Память OmniAI
tags: [rag, security, windows11]
type: architecture_ref
---

# Шлюз и Память OmniAI

Связано через [[Proxy Isolation]] и #obsidian-index.

## Гибридный поиск RRF

Уникальный факт Vault: OMNIAI_OBSIDIAN_CANARY_RU_991 работает поверх FTS5 и sqlite-vec.
""",
        encoding="utf-8",
    )
    (vault_dir / "style_guide.md").write_text(
        """---
title: Авторский стиль
tags: [writing]
---

# Авторский стиль

Пиши короткими абзацами без воды.
""",
        encoding="utf-8",
    )

    project_dir = tmp_path / "sample_project"
    (project_dir / "src").mkdir(parents=True)
    (project_dir / "AGENTS.md").write_text(
        "# Project Contract\n" + "Rule: PROJECT_CANARY_RULE_42.\n",
        encoding="utf-8",
    )
    (project_dir / "src" / "main.py").write_text(
        'def run_app() -> str:\n    return "FILE_CANARY_HELLO_2A"\n',
        encoding="utf-8",
    )

    skills_dir = _create_isolated_skills_dir(tmp_path)
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        skills_dir_override=skills_dir,
        obsidian_debounce_sec=0.05,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    ws_validator = _ws_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Configure Obsidian Vault & verify status + config persistence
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
        status_json = r_cfg.json()
        assert status_json["vault_configured"] is True
        assert status_json["watcher_active"] is True
        assert status_json["sqlite_vec_available"] is True
        assert status_json["embedding_dim"] == 1024
        assert status_json["notes_count"] == 2
        assert status_json["chunks_count"] >= 2

        # Protected path rejected
        r_bad_vault = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={"vault_path": r"C:\Windows"},
        )
        assert r_bad_vault.status_code == 403

        # 2. Idempotent incremental reindex skips unchanged notes
        r_reidx = client.post("/api/v1/memory/obsidian/reindex", headers=headers, json={"full": False})
        assert r_reidx.status_code == 202
        assert r_reidx.json()["skipped_notes"] == 2
        assert r_reidx.json()["indexed_notes"] == 0

        # 3. Hybrid RRF Search (Russian + English BM25 & vector)
        r_search = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={"query": "гибридный поиск FTS5 OMNIAI_OBSIDIAN_CANARY_RU_991", "tags": ["rag"], "limit": 5},
        )
        assert r_search.status_code == 200
        s_data = r_search.json()
        assert s_data["mode_used"] == "hybrid_rrf"
        assert s_data["total_hits"] >= 1
        top_hit = s_data["chunks"][0]
        assert "OMNIAI_OBSIDIAN_CANARY_RU_991" in top_hit["content"]
        assert top_hit["citation"].startswith("[[Шлюз и Память OmniAI")
        assert top_hit["fts_rank"] == 1
        assert top_hit["vec_rank"] is not None

        # Semantic-only query (vec)
        r_vec = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={"query": "короткими абзацами стиль текста", "mode": "vec", "limit": 3},
        )
        assert r_vec.status_code == 200
        assert r_vec.json()["mode_used"] == "vec_only"
        assert len(r_vec.json()["chunks"]) >= 1

        # Note reading + SafePathResolver security
        r_note = client.get(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            params={"rel_path": "architecture/gateway_rag.md", "section": "Гибридный поиск"},
        )
        assert r_note.status_code == 200
        assert "OMNIAI_OBSIDIAN_CANARY_RU_991" in r_note.json()["content"]
        assert "Proxy Isolation" in r_note.json()["outgoing_links"]

        r_trav_note = client.get(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            params={"rel_path": "../sample_project/AGENTS.md"},
        )
        assert r_trav_note.status_code == 403

        r_ads_note = client.get(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            params={"rel_path": "style_guide.md:hidden"},
        )
        assert r_ads_note.status_code == 403

        # 4. Watchdog live update & deletion
        live_note = vault_dir / "live_watch_note.md"
        live_note.write_text(
            "# Живой наблюдатель\n\n" + "WATCHDOG_LIVE_SYNC_777.\n",
            encoding="utf-8",
        )
        found_live = False
        for _ in range(40):
            res_live = client.post(
                "/api/v1/memory/obsidian/search",
                headers=headers,
                json={"query": "WATCHDOG_LIVE_SYNC_777", "mode": "fts"},
            ).json()
            if res_live["total_hits"] >= 1:
                found_live = True
                break
            time.sleep(0.05)
        assert found_live is True

        live_note.unlink()
        removed_live = False
        for _ in range(40):
            res_after = client.post(
                "/api/v1/memory/obsidian/search",
                headers=headers,
                json={"query": "WATCHDOG_LIVE_SYNC_777", "mode": "fts"},
            ).json()
            if res_after["total_hits"] == 0:
                removed_live = True
                break
            time.sleep(0.05)
        assert removed_live is True

        # 5. Skills Progressive Disclosure REST API
        r_skills = client.get("/api/v1/skills", headers=headers)
        assert r_skills.status_code == 200
        skills_list = r_skills.json()
        assert len(skills_list) == 1
        assert skills_list[0]["name"] == "meta-feature-delivery"
        assert "SKILL_BODY_CANARY_2A" not in json.dumps(skills_list)

        r_tmpl = client.get("/api/v1/skills/template", headers=headers)
        assert r_tmpl.status_code == 200
        assert "template-skill-name" in r_tmpl.json()["markdown_content"]

        r_skill_detail = client.get("/api/v1/skills/meta-feature-delivery", headers=headers)
        assert r_skill_detail.status_code == 200
        assert "SKILL_BODY_CANARY_2A" in r_skill_detail.json()["body"]
        assert r_skill_detail.json()["references"] == ["checklist.md"]

        r_ref = client.get(
            "/api/v1/skills/meta-feature-delivery/reference",
            headers=headers,
            params={"path": "checklist.md"},
        )
        assert r_ref.status_code == 200
        assert "Phase 3 Lazy Reference OK" in r_ref.json()["content"]

        r_create_skill = client.post(
            "/api/v1/skills",
            headers=headers,
            json={
                "name": "custom-code-audit",
                "description": "Локальный аудит кода Stage 2.",
                "categories": [7],
                "triggers": ["аудит"],
            },
        )
        assert r_create_skill.status_code == 201
        assert r_create_skill.json()["header"]["name"] == "custom-code-audit"

        # 6. Projects API + AGENTS.md + SafePathResolver file reads
        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "Sample Repo", "root_path": str(project_dir)},
        )
        assert r_proj.status_code == 201
        proj_id = r_proj.json()["id"]

        r_act = client.post(f"/api/v1/projects/{proj_id}/activate", headers=headers)
        assert r_act.status_code == 200
        assert r_act.json()["is_active"] is True

        r_agents = client.get(f"/api/v1/projects/{proj_id}/agents-md", headers=headers)
        assert r_agents.status_code == 200
        assert r_agents.json()["exists"] is True
        assert "PROJECT_CANARY_RULE_42" in r_agents.json()["content"]

        r_files = client.get(
            f"/api/v1/projects/{proj_id}/files",
            headers=headers,
            params={"q": "main.py"},
        )
        assert r_files.status_code == 200
        assert [f["rel_path"] for f in r_files.json()] == ["src/main.py"]

        r_file = client.get(
            f"/api/v1/projects/{proj_id}/file",
            headers=headers,
            params={"path": "src/main.py"},
        )
        assert r_file.status_code == 200
        assert "FILE_CANARY_HELLO_2A" in r_file.json()["content"]

        r_bad_file = client.get(
            f"/api/v1/projects/{proj_id}/file",
            headers=headers,
            params={"path": "../obsidian_vault/style_guide.md"},
        )
        assert r_bad_file.status_code == 403

        # 7. Chat completion with @obsidian, @skill, @file -> mock/mock-fast reflects context & receipt
        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "project_id": proj_id,
                    "prompt": "Объясни гибридный поиск @obsidian:OMNIAI_OBSIDIAN_CANARY_RU_991 @skill:meta-feature-delivery @file:src/main.py",
                    "explicit_provider_id": "mock",
                    "explicit_model_id": "mock/mock-fast",
                },
            )
            assert r_chat.status_code == 202
            accepted = r_chat.json()
            conv_id = accepted["conversation_id"]
            msg_id = accepted["message_id"]
            receipt = accepted["receipt"]

            assert "meta-feature-delivery" in receipt["activated_skills"]
            assert receipt["obsidian_chunks_count"] >= 1
            assert any("Шлюз и Память OmniAI" in ref["citation"] for ref in receipt["obsidian_refs"])
            assert receipt["attached_files"] == ["src/main.py"]

            deltas: list[str] = []
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.delta" and ev["payload"]["message_id"] == msg_id:
                    deltas.append(ev["payload"]["delta_text"])
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == msg_id:
                    break

            full_reply = "".join(deltas)
            assert "meta-feature-delivery" in full_reply
            assert "SKILL_BODY_CANARY_2A" in full_reply
            assert "OMNIAI_OBSIDIAN_CANARY_RU_991" in full_reply
            assert "src/main.py" in full_reply
            assert "FILE_CANARY_HELLO_2A" in full_reply

            # Conversation reload preserves attachments, obsidian_refs, skills_used, and receipt
            r_conv = client.get(f"/api/v1/conversations/{conv_id}", headers=headers)
            assert r_conv.status_code == 200
            conv_msgs = r_conv.json()["messages"]
            assert conv_msgs[0]["attachments"] == ["src/main.py"]
            assert "meta-feature-delivery" in conv_msgs[0]["skills_used"]
            assert len(conv_msgs[0]["obsidian_refs"]) >= 1
            assert conv_msgs[1]["receipt"]["obsidian_chunks_count"] >= 1

            # 1-click escalation preserves Stage 2 context
            r_esc = client.post(
                "/api/v1/chat/escalate",
                headers=headers,
                json={"receipt_id": receipt["id"], "target_model_id": "mock/mock-reasoning"},
            )
            assert r_esc.status_code == 202
            esc_data = r_esc.json()
            assert esc_data["receipt"]["obsidian_chunks_count"] >= 1
            assert "meta-feature-delivery" in esc_data["receipt"]["activated_skills"]
            assert esc_data["receipt"]["attached_files"] == ["src/main.py"]
            esc_msg_id = esc_data["message_id"]
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == esc_msg_id:
                    break

        # Traversal via @file in chat must return 403 PATH_SECURITY_ERROR
        r_bad_chat = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "project_id": proj_id,
                "prompt": "Покажи @file:../../secret.txt",
                "explicit_provider_id": "mock",
                "explicit_model_id": "mock/mock-fast",
            },
        )
        assert r_bad_chat.status_code == 403
        assert r_bad_chat.json()["error_code"] == "PATH_SECURITY_ERROR"

    # Verify vec0 and fts5 remained synchronized after live deletion
    conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        conn.load_extension(sqlite_vec.loadable_path())
        chunks_cnt = conn.execute("SELECT COUNT(*) FROM obsidian_chunks;").fetchone()[0]
        vec_cnt = conn.execute("SELECT COUNT(*) FROM obsidian_chunks_vec;").fetchone()[0]
        assert chunks_cnt == vec_cnt
    finally:
        conn.close()


def test_obsidian_graph_endpoint_parses_wikilinks_markdown_and_empty_vault(tmp_path: Path) -> None:
    data_dir = tmp_path / "graph_data"
    empty_vault = tmp_path / "empty_vault"
    empty_vault.mkdir(parents=True)

    vault_dir = tmp_path / "graph_vault"
    (vault_dir / "Architecture").mkdir(parents=True)
    (vault_dir / "Daily").mkdir(parents=True)

    (vault_dir / "Architecture" / "Hub.md").write_text(
        """---
title: Hub Overview
tags: [core, rag]
---
# Hub Overview

Connects [[Routing|Router Alias]], [[Storage#RRF]], [Deploy](../Daily/Deploy.md), and [[Future Node]].
Also tagged #obsidian-graph.
""",
        encoding="utf-8",
    )
    (vault_dir / "Architecture" / "Routing.md").write_text(
        "# Routing Engine\n\nGateway routing foundation.\n",
        encoding="utf-8",
    )
    (vault_dir / "Architecture" / "Storage.md").write_text(
        "# Storage\n\n## RRF\n\nHybrid index #rag.\n",
        encoding="utf-8",
    )
    (vault_dir / "Daily" / "Deploy.md").write_text(
        "# Deploy Notes\n\nBack to [Hub](../Architecture/Hub.md).\n",
        encoding="utf-8",
    )

    skills_dir = _create_isolated_skills_dir(tmp_path)
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        skills_dir_override=skills_dir,
        obsidian_debounce_sec=0.05,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Unconfigured vault returns empty graph without error
        r_unconfigured = client.get("/api/v1/memory/obsidian/graph", headers=headers)
        assert r_unconfigured.status_code == 200
        g0 = r_unconfigured.json()
        assert g0 == {
            "vault_configured": False,
            "nodes": [],
            "edges": [],
            "stats": {"total_nodes": 0, "total_edges": 0, "folders": []},
        }

        # 2. Configured empty vault (0 notes) returns vault_configured=False and empty lists
        r_empty_cfg = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={"vault_path": str(empty_vault), "embedding_mode": "local_deterministic", "auto_reindex": True},
        )
        assert r_empty_cfg.status_code == 200
        r_empty_graph = client.get("/api/v1/memory/obsidian/graph", headers=headers)
        assert r_empty_graph.status_code == 200
        assert r_empty_graph.json()["vault_configured"] is False
        assert r_empty_graph.json()["nodes"] == []
        assert r_empty_graph.json()["edges"] == []

        # 3. Populated vault builds full graph of wikilinks, markdown links, tags, folders, and unresolved nodes
        r_cfg = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={"vault_path": str(vault_dir), "embedding_mode": "local_deterministic", "auto_reindex": True},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["notes_count"] == 4

        r_graph = client.get("/api/v1/memory/obsidian/graph", headers=headers)
        assert r_graph.status_code == 200
        g = r_graph.json()
        assert g["vault_configured"] is True
        nodes_by_id = {n["id"]: n for n in g["nodes"]}

        assert "Architecture/Hub.md" in nodes_by_id
        assert "Architecture/Routing.md" in nodes_by_id
        assert "Architecture/Storage.md" in nodes_by_id
        assert "Daily/Deploy.md" in nodes_by_id
        assert "unresolved:future node" in nodes_by_id

        hub_node = nodes_by_id["Architecture/Hub.md"]
        assert hub_node["folder"] == "Architecture"
        assert set(hub_node["tags"]) >= {"core", "rag", "obsidian-graph"}
        assert hub_node["unresolved"] is False
        assert hub_node["degree"] >= 4

        unresolved_node = nodes_by_id["unresolved:future node"]
        assert unresolved_node["unresolved"] is True

        edges_set = {(e["source"], e["target"], e["kind"]) for e in g["edges"]}
        assert ("Architecture/Hub.md", "Architecture/Routing.md", "wikilink") in edges_set
        assert ("Architecture/Hub.md", "Architecture/Storage.md", "wikilink") in edges_set
        assert ("Architecture/Hub.md", "unresolved:future node", "wikilink") in edges_set
        assert ("Architecture/Hub.md", "Daily/Deploy.md", "markdown") in edges_set
        assert ("Daily/Deploy.md", "Architecture/Hub.md", "markdown") in edges_set

        assert g["stats"]["total_nodes"] == len(g["nodes"])
        assert g["stats"]["total_edges"] == len(g["edges"])
        assert g["stats"]["folders"] == ["Architecture", "Daily"]

        # 4. max_nodes parameter bounds output size safely
        r_limited = client.get("/api/v1/memory/obsidian/graph", headers=headers, params={"max_nodes": 2})
        assert r_limited.status_code == 200
        limited = r_limited.json()
        assert len(limited["nodes"]) == 2
        assert limited["stats"]["total_nodes"] == 2
        kept_ids = {n["id"] for n in limited["nodes"]}
        for edge in limited["edges"]:
            assert edge["source"] in kept_ids
            assert edge["target"] in kept_ids


def test_obsidian_put_note_updates_graph_and_chat_rag_context(tmp_path: Path) -> None:
    data_dir = tmp_path / "note_save_data"
    vault_dir = tmp_path / "note_save_vault"
    (vault_dir / "Architecture").mkdir(parents=True)

    (vault_dir / "Architecture" / "Hub.md").write_text(
        "# Hub Overview\n\nInitial overview note.\n",
        encoding="utf-8",
    )

    skills_dir = _create_isolated_skills_dir(tmp_path)
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        skills_dir_override=skills_dir,
        obsidian_debounce_sec=0.05,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    ws_validator = _ws_validator()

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
        assert r_cfg.json()["notes_count"] == 1

        # Path traversal and non-md files must be rejected safely
        r_trav = client.put(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            json={"path": "../escape.md", "content": "# Bad"},
        )
        assert r_trav.status_code == 403
        assert r_trav.json()["error_code"] == "PATH_SECURITY_ERROR"

        r_ext = client.put(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            json={"path": "Inbox/script.py", "content": "print(1)"},
        )
        assert r_ext.status_code == 400
        assert r_ext.json()["error_code"] == "INVALID_NOTE_PATH"

        r_hidden = client.put(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            json={"path": ".obsidian/secret.md", "content": "# Hidden"},
        )
        assert r_hidden.status_code == 403

        # 1. Edit existing note via PUT /api/v1/memory/obsidian/note with unique canary phrase and [[wikilink]]
        canary_phrase = "OBSIDIAN_LIVE_EDIT_CANARY_9921"
        r_edit = client.put(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            json={
                "path": "Architecture/Hub.md",
                "content": (
                    "---\n"
                    "title: Hub Overview\n"
                    "tags: [core, live-edit]\n"
                    "---\n\n"
                    "# Hub Overview\n\n"
                    f"Updated detail: {canary_phrase} and linked [[Fresh Graph Target]].\n"
                ),
            },
        )
        assert r_edit.status_code == 200
        edit_json = r_edit.json()
        assert edit_json["rel_path"] == "Architecture/Hub.md"
        assert edit_json["created"] is False
        assert edit_json["indexed"] is True
        assert edit_json["chunks_count"] >= 1
        assert "Fresh Graph Target" in edit_json["outgoing_links"]

        # 2. Graph immediately reflects the new outgoing wikilink
        r_graph_1 = client.get("/api/v1/memory/obsidian/graph", headers=headers)
        assert r_graph_1.status_code == 200
        g1 = r_graph_1.json()
        assert {
            "source": "Architecture/Hub.md",
            "target": "unresolved:fresh graph target",
            "kind": "wikilink",
        } in g1["edges"]

        # Create the unresolved note directly in nested folder and confirm graph resolves edge
        r_create = client.put(
            "/api/v1/memory/obsidian/note",
            headers=headers,
            json={
                "path": "Inbox/Fresh Graph Target.md",
                "content": "# Fresh Graph Target\n\nCreated straight from graph.\n",
            },
        )
        assert r_create.status_code == 200
        assert r_create.json()["created"] is True
        assert (vault_dir / "Inbox" / "Fresh Graph Target.md").is_file()

        r_graph_2 = client.get("/api/v1/memory/obsidian/graph", headers=headers)
        assert r_graph_2.status_code == 200
        g2 = r_graph_2.json()
        assert {
            "source": "Architecture/Hub.md",
            "target": "Inbox/Fresh Graph Target.md",
            "kind": "wikilink",
        } in g2["edges"]

        # 3. RAG search and Chat ContextBuilder immediately load the unique updated phrase
        r_search = client.post(
            "/api/v1/memory/obsidian/search",
            headers=headers,
            json={"query": canary_phrase, "mode": "fts", "limit": 5},
        )
        assert r_search.status_code == 200
        assert r_search.json()["total_hits"] >= 1
        assert canary_phrase in r_search.json()["chunks"][0]["content"]

        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": f"Расскажи про @obsidian:Architecture/Hub.md и {canary_phrase}",
                    "explicit_provider_id": "mock",
                    "explicit_model_id": "mock/mock-fast",
                },
            )
            assert r_chat.status_code == 202
            chat_data = r_chat.json()
            receipt = chat_data["receipt"]
            msg_id = chat_data["message_id"]

            assert receipt["obsidian_chunks_count"] >= 1
            assert any(
                ref["rel_path"] == "Architecture/Hub.md" and canary_phrase in ref["snippet"]
                for ref in receipt["obsidian_refs"]
            )

            deltas: list[str] = []
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.delta" and ev["payload"]["message_id"] == msg_id:
                    deltas.append(ev["payload"]["delta_text"])
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == msg_id:
                    break

            assert canary_phrase in "".join(deltas)
