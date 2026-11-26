# ruff: noqa: RUF001
"""Integration & Chaos tests for Stage 5A Pipelines, Artifact Store, Pairing, Handoff Scope & Clipping."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import sqlite3
import time
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from starlette.testclient import WebSocketDenialResponse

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


def _wait_pipeline_ws_status(
    ws: Any,
    run_id: str,
    target_statuses: set[str],
    validator: Draft202012Validator,
    max_events: int = 100,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(max_events):
        ev = ws.receive_json()
        validator.validate(ev)
        events.append(ev)
        if ev.get("event_type") == "pipeline.stage_update":
            p = ev.get("payload", {})
            if p.get("pipeline_run_id") == run_id and p.get("status") in target_statuses:
                return events
    raise AssertionError(f"Timed out waiting for pipeline run {run_id} in {target_statuses}")


def test_offline_pipelines_end_to_end_slides_tts_asr_and_obsidian(tmp_path: Path) -> None:
    vault_dir = tmp_path / "obsidian_vault"
    vault_dir.mkdir()
    (vault_dir / "architecture.md").write_text(
        "# OmniAI Hub\n\nЛокальные пайплайны работают офлайн и сохраняют артефакты.\n",
        encoding="utf-8",
    )

    settings = load_settings(
        argv=[
            "--data-dir",
            str(tmp_path / "hub_data"),
            "--mode",
            "dev",
            "--enable-mock",
            "--obsidian-vault",
            str(vault_dir),
        ],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    headers = {"Authorization": f"Bearer {settings.boot_session_token}", "Origin": "http://localhost:5173"}
    validator = _ws_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. List pipelines (including 7 templates)
        r_list = client.get("/api/v1/pipelines", headers=headers)
        assert r_list.status_code == 200
        pids = {p["pipeline_id"] for p in r_list.json()}
        assert {"slides_deck", "tts_voiceover", "audio_transcribe_to_md", "media_storyboard", "author_style_text", "music_audio_studio", "deep_research_obsidian"}.issubset(pids)

        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            # 2. Run slides_deck via alias 'presentations_builder'
            r_slides = client.post(
                "/api/v1/pipelines/presentations_builder/run",
                headers=headers,
                json={"inputs": {"topic": "OmniAI Hub Offline Architecture", "slides_count": 4}},
            )
            assert r_slides.status_code == 202
            slides_run_id = r_slides.json()["id"]
            assert r_slides.json()["resolved_pipeline_id"] == "slides_deck"

            _wait_pipeline_ws_status(ws, slides_run_id, {"COMPLETED"}, validator)
            r_slides_get = client.get(f"/api/v1/pipelines/runs/{slides_run_id}", headers=headers)
            assert r_slides_get.status_code == 200
            slides_run = r_slides_get.json()
            assert slides_run["status"] == "COMPLETED"
            art_types = {a["artifact_type"] for a in slides_run["artifacts"]}
            assert {"markdown", "html", "pdf"}.issubset(art_types)

            # Download HTML (inline) & PDF (attachment)
            html_art = next(a for a in slides_run["artifacts"] if a["artifact_type"] == "html")
            r_dl_html = client.get(
                f"/api/v1/artifacts/{html_art['id']}/download?inline=true",
                headers=headers,
            )
            assert r_dl_html.status_code == 200
            assert "inline" in r_dl_html.headers.get("content-disposition", "")
            assert "OmniAI Hub Offline Architecture" in r_dl_html.text

            pdf_art = next(a for a in slides_run["artifacts"] if a["artifact_type"] == "pdf")
            r_dl_pdf = client.get(f"/api/v1/artifacts/{pdf_art['id']}/download", headers=headers)
            assert r_dl_pdf.status_code == 200
            assert r_dl_pdf.content.startswith(b"%PDF-1.4")
            assert b"/Count 4" in r_dl_pdf.content

            # Pin artifact + export Markdown artifact to Obsidian
            md_art = next(a for a in slides_run["artifacts"] if a["artifact_type"] == "markdown")
            r_pin = client.patch(
                f"/api/v1/artifacts/{md_art['id']}",
                headers=headers,
                json={"pinned": True},
            )
            assert r_pin.status_code == 200
            assert r_pin.json()["pinned"] is True

            r_obs = client.post(
                f"/api/v1/artifacts/{md_art['id']}/save-to-obsidian",
                headers=headers,
                json={"folder": "Presentations", "title": "OmniAI Deck"},
            )
            assert r_obs.status_code == 200
            assert r_obs.json()["indexed"] is True

            # 3. Run tts_voiceover -> real WAV -> chain into audio_transcribe_to_md
            r_tts = client.post(
                "/api/v1/pipelines/tts_voiceover/run",
                headers=headers,
                json={"inputs": {"text": "Проверка синтеза речи 2026 г. на 100% офлайн."}},
            )
            assert r_tts.status_code == 202
            tts_run_id = r_tts.json()["id"]
            _wait_pipeline_ws_status(ws, tts_run_id, {"COMPLETED"}, validator)

            tts_arts = client.get(f"/api/v1/artifacts?pipeline_run_id={tts_run_id}", headers=headers).json()
            assert len(tts_arts) == 1
            wav_art = tts_arts[0]
            assert wav_art["artifact_type"] == "audio"

            r_wav = client.get(f"/api/v1/artifacts/{wav_art['id']}/download", headers=headers)
            assert r_wav.status_code == 200
            with wave.open(io.BytesIO(r_wav.content), "rb") as wf:
                assert wf.getnchannels() == 1
                assert wf.getnframes() > 1000

            # Chain WAV artifact into audio_transcribe_to_md
            r_asr = client.post(
                "/api/v1/pipelines/audio_transcribe_to_md/run",
                headers=headers,
                json={"inputs": {"source_artifact_id": wav_art["id"], "language": "ru"}},
            )
            assert r_asr.status_code == 202
            asr_run_id = r_asr.json()["id"]
            _wait_pipeline_ws_status(ws, asr_run_id, {"COMPLETED"}, validator)
            asr_arts = client.get(f"/api/v1/artifacts?pipeline_run_id={asr_run_id}", headers=headers).json()
            assert len(asr_arts) == 2
            tr_art = next(a for a in asr_arts if a["filename"] == "transcript.md")
            r_tr_dl = client.get(f"/api/v1/artifacts/{tr_art['id']}/download", headers=headers)
            assert "2026 года" in r_tr_dl.text

            # 4. Run remaining 4 pipelines offline cleanly
            remaining = [
                ("media_storyboard", {"concept": "Локальный оркестратор кода"}),
                ("author_style_text", {"topic": "Принципы Local-First в Windows 11"}),
                ("music_audio_studio", {"mood_idea": "Ночной синтвейв за терминалом"}),
                ("deep_research_obsidian", {"research_question": "Безопасность SQLite WAL и FTS5", "save_to_vault": True}),
            ]
            for pid, p_inputs in remaining:
                r_p = client.post(
                    f"/api/v1/pipelines/{pid}/run",
                    headers=headers,
                    json={"inputs": p_inputs},
                )
                assert r_p.status_code == 202
                _wait_pipeline_ws_status(ws, r_p.json()["id"], {"COMPLETED"}, validator)

        # 5. Path traversal blocked on audio_path input
        r_bad_path = client.post(
            "/api/v1/pipelines/audio_transcribe_to_md/run",
            headers=headers,
            json={"inputs": {"audio_path": "../../outside.wav"}},
        )
        assert r_bad_path.status_code == 403
        assert r_bad_path.json()["error_code"] == "PATH_SECURITY_ERROR"

        # 6. Verify runs list & audit hash-chain
        r_runs = client.get("/api/v1/pipelines/runs?limit=20", headers=headers)
        assert r_runs.status_code == 200
        assert len(r_runs.json()) >= 7

        r_verify = client.get("/api/v1/audit/verify-chain", headers=headers)
        assert r_verify.status_code == 200
        assert r_verify.json()["valid"] is True


def test_pairing_hmac_scope_isolation_ws_reconnect_handoff_and_clipping(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    settings = load_settings(
        argv=[
            "--data-dir",
            str(tmp_path / "hub_data"),
            "--mode",
            "dev",
            "--enable-mock",
            "--obsidian-vault",
            str(vault_dir),
        ],
        environ={},
    )
    keyring = InMemoryKeyring()
    app = create_app(settings=settings, keyring_backend=keyring)
    admin_headers = {"Authorization": f"Bearer {settings.boot_session_token}", "Origin": "http://localhost:5173"}
    ext_id = "abcdefghijklmnopabcdefghijklmnop"  # valid 32-char Chromium extension ID
    ext_origin = f"chrome-extension://{ext_id}"
    ext_secret = "super-strong-client-secret-32-chars-min-999"
    validator = _ws_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Start pairing & test 3 invalid attempts burn the code
        r_start1 = client.post("/api/v1/auth/pairing/start", headers=admin_headers)
        assert r_start1.status_code == 200
        code1 = r_start1.json()["pairing_code"]

        for _ in range(3):
            r_bad = client.post(
                "/api/v1/auth/pairing/exchange",
                headers={"Origin": ext_origin},
                json={"pairing_code": "WRONGCODE", "client_name": "Chrome Ext", "client_secret": ext_secret},
            )
            assert r_bad.status_code == 403

        # Now original code1 must be burned!
        r_burned = client.post(
            "/api/v1/auth/pairing/exchange",
            headers={"Origin": ext_origin},
            json={"pairing_code": code1, "client_name": "Chrome Ext", "client_secret": ext_secret},
        )
        assert r_burned.status_code == 403

        # Foreign evil web Origin must also be rejected on pairing exchange
        r_start2 = client.post("/api/v1/auth/pairing/start", headers=admin_headers)
        code2 = r_start2.json()["pairing_code"]
        r_evil = client.post(
            "/api/v1/auth/pairing/exchange",
            headers={"Origin": "https://evil.com"},
            json={"pairing_code": code2, "client_name": "Evil", "client_secret": ext_secret},
        )
        assert r_evil.status_code == 403
        assert r_evil.json()["error_code"] == "ORIGIN_BLOCKED"

        # 2. Valid pairing exchange pins extension ID and issues scoped token
        r_ex = client.post(
            "/api/v1/auth/pairing/exchange",
            headers={"Origin": ext_origin},
            json={"pairing_code": code2, "client_name": "Chrome MV3", "client_secret": ext_secret},
        )
        assert r_ex.status_code == 200
        ex_data = r_ex.json()
        client_id = ex_data["client_id"]
        handoff_token = ex_data["handoff_bearer_token"]
        assert ex_data["pinned_extension_id"] == ext_id

        # Secret must NOT appear in SQLite handoff_clients
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            row = conn.execute("SELECT secret_hash FROM handoff_clients WHERE id = ?;", (client_id,)).fetchone()
            assert row is not None
            assert row[0] != ext_secret
            assert row[0] == hashlib.sha256(ext_secret.encode("utf-8")).hexdigest()
        finally:
            conn.close()

        # 3. Scope isolation: handoff_bearer_token MUST fail with 403 on admin routes & main WS
        r_scope_prov = client.get(
            "/api/v1/providers",
            headers={"Authorization": f"Bearer {handoff_token}"},
        )
        assert r_scope_prov.status_code == 403
        assert r_scope_prov.json()["error_code"] == "HANDOFF_SCOPE_FORBIDDEN"

        r_scope_origin = client.get(
            "/api/v1/providers",
            headers={"Authorization": f"Bearer {handoff_token}", "Origin": ext_origin},
        )
        assert r_scope_origin.status_code == 403

        with (
            pytest.raises(WebSocketDenialResponse),
            client.websocket_connect(
                f"/api/v1/ws?token={handoff_token}",
                headers={"Host": "127.0.0.1:18470", "Origin": ext_origin},
            ),
        ):
            pass

        # 4. Phase 2 HMAC token exchange + replay protection
        ts = int(time.time())
        nonce = "nonce-unique-123456"
        sig = hmac.new(
            ext_secret.encode("utf-8"),
            f"{client_id}:{ts}:{nonce}".encode(),
            hashlib.sha256,
        ).hexdigest()
        r_tok = client.post(
            "/api/v1/auth/handoff-token",
            headers={"Origin": ext_origin},
            json={"client_id": client_id, "timestamp": ts, "nonce": nonce, "signature_hmac": sig},
        )
        assert r_tok.status_code == 200
        scoped_token2 = r_tok.json()["handoff_bearer_token"]

        # Replay of identical nonce must be rejected
        r_replay = client.post(
            "/api/v1/auth/handoff-token",
            headers={"Origin": ext_origin},
            json={"client_id": client_id, "timestamp": ts, "nonce": nonce, "signature_hmac": sig},
        )
        assert r_replay.status_code == 401

        # 5. Chaos test: Extension connects to /api/v1/handoff/ws, pipeline pauses at AWAITING_HANDOFF,
        # extension disconnects mid-handoff, reconnects, receives re-dispatch, and submits via REST fallback!
        ext_headers = {"Authorization": f"Bearer {scoped_token2}", "Origin": ext_origin}
        with (
            client.websocket_connect(
                f"/api/v1/ws?token={settings.boot_session_token}",
                headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
            ) as ui_ws,
            client.websocket_connect(
                f"/api/v1/handoff/ws?token={scoped_token2}",
                headers={"Host": "127.0.0.1:18470", "Origin": ext_origin},
            ) as ext_ws,
        ):
            r_gamma_run = client.post(
                "/api/v1/pipelines/slides_deck/run",
                headers=admin_headers,
                json={"inputs": {"topic": "Gamma Chaos Test", "use_gamma_handoff": True}},
            )
            assert r_gamma_run.status_code == 202
            gamma_run_id = r_gamma_run.json()["id"]

            dispatch_msg = ext_ws.receive_json()
            validator.validate(dispatch_msg)
            assert dispatch_msg["event_type"] == "handoff.dispatch"
            session_id = dispatch_msg["payload"]["session_id"]
            assert dispatch_msg["payload"]["target_site"] == "gamma"

            _wait_pipeline_ws_status(ui_ws, gamma_run_id, {"AWAITING_HANDOFF"}, validator)

        # Extension WS is now closed (mid-handoff disconnect). Reconnect and verify automatic re-dispatch:
        with client.websocket_connect(
            f"/api/v1/handoff/ws?token={scoped_token2}",
            headers={"Host": "127.0.0.1:18470", "Origin": ext_origin},
        ) as ext_ws2:
            redispatch = ext_ws2.receive_json()
            assert redispatch["event_type"] == "handoff.dispatch"
            assert redispatch["payload"]["session_id"] == session_id

            # Deliver result via REST fallback
            r_sub = client.post(
                f"/api/v1/handoff/sessions/{session_id}/submit",
                headers=ext_headers,
                json={"result": {"presentation_url": "https://gamma.app/docs/demo-123"}, "fallback_clipboard": True},
            )
            assert r_sub.status_code == 200
            assert r_sub.json()["status"] == "COMPLETED"
            assert r_sub.json()["fallback_clipboard"] is True

        r_run_done = client.get(f"/api/v1/pipelines/runs/{gamma_run_id}", headers=admin_headers)
        assert r_run_done.status_code == 200
        assert r_run_done.json()["status"] == "COMPLETED"

        # 6. Extension Clipping endpoints: save_to_obsidian, send_to_chat, run_pipeline
        r_clip_obs = client.post(
            "/api/v1/handoff/clip",
            headers=ext_headers,
            json={
                "action": "save_to_obsidian",
                "title": "FastAPI Security Notes",
                "url": "https://example.com/security",
                "selected_text": "Per-boot bearer tokens and strict Origin checks prevent CSRF.",
                "tags": ["security", "fastapi"],
            },
        )
        assert r_clip_obs.status_code == 200
        rel_note = r_clip_obs.json()["obsidian_rel_path"]
        assert rel_note is not None
        assert (vault_dir / rel_note).is_file()

        r_clip_chat = client.post(
            "/api/v1/handoff/clip",
            headers=ext_headers,
            json={
                "action": "send_to_chat",
                "title": "Clip to Chat",
                "selected_text": "Объясни преимущества WAL режима SQLite",
            },
        )
        assert r_clip_chat.status_code == 200
        assert r_clip_chat.json()["conversation_id"] is not None

        r_clip_pipe = client.post(
            "/api/v1/handoff/clip",
            headers=ext_headers,
            json={
                "action": "run_pipeline",
                "pipeline_id": "tts_voiceover",
                "selected_text": "Озвучить выделенный текст из браузера.",
            },
        )
        assert r_clip_pipe.status_code == 200
        assert r_clip_pipe.json()["pipeline_run_id"] is not None

        # 7. Revoke client -> scoped token stops working immediately
        r_clients = client.get("/api/v1/handoff/clients", headers=admin_headers)
        assert r_clients.status_code == 200
        assert any(c["id"] == client_id and not c["is_revoked"] for c in r_clients.json())

        r_rev = client.delete(f"/api/v1/handoff/clients/{client_id}", headers=admin_headers)
        assert r_rev.status_code == 204

        r_after_rev = client.get("/api/v1/handoff/sessions", headers=ext_headers)
        assert r_after_rev.status_code in (401, 403)

        # 8. Cancel active AWAITING_HANDOFF pipeline + session flow
        # Re-pair quickly to test cancel
        r_start3 = client.post("/api/v1/auth/pairing/start", headers=admin_headers)
        r_ex3 = client.post(
            "/api/v1/auth/pairing/exchange",
            headers={"Origin": ext_origin},
            json={
                "pairing_code": r_start3.json()["pairing_code"],
                "client_name": "Chrome MV3 Re-paired",
                "client_secret": ext_secret,
            },
        )
        assert r_ex3.status_code == 200
        tok3 = r_ex3.json()["handoff_bearer_token"]

        with client.websocket_connect(
            f"/api/v1/handoff/ws?token={tok3}",
            headers={"Host": "127.0.0.1:18470", "Origin": ext_origin},
        ) as ext_ws3:
            r_music = client.post(
                "/api/v1/pipelines/music_audio_studio/run",
                headers=admin_headers,
                json={"inputs": {"mood_idea": "Ambient Pad", "use_suno_handoff": True}},
            )
            assert r_music.status_code == 202
            music_run_id = r_music.json()["id"]
            d_music = ext_ws3.receive_json()
            music_sess_id = d_music["payload"]["session_id"]

            r_cancel_sess = client.post(
                f"/api/v1/handoff/sessions/{music_sess_id}/cancel",
                headers={"Authorization": f"Bearer {tok3}", "Origin": ext_origin},
            )
            assert r_cancel_sess.status_code == 200
            assert r_cancel_sess.json()["status"] == "CANCELLED"

            r_cancel_run = client.post(
                f"/api/v1/pipelines/runs/{music_run_id}/cancel",
                headers=admin_headers,
            )
            assert r_cancel_run.status_code == 200
            assert r_cancel_run.json()["status"] == "CANCELLED"

        # 9. Audit chain intact
        r_audit_ok = client.get("/api/v1/audit/verify-chain", headers=admin_headers)
        assert r_audit_ok.status_code == 200
        assert r_audit_ok.json()["valid"] is True
