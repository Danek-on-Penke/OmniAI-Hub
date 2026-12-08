# ruff: noqa: RUF001
"""Integration tests for Stage 4B: Code-Safe RU<->EN translator and audio/video transcription."""

from __future__ import annotations

import asyncio
import io
import subprocess
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.core.models import CostTier, ProviderModel
from app.main import create_app
from app.services.media_transcriber import MediaTranscribeEngine
from app.services.translator import (
    ExternalTranslatorProvider,
    TranslatorEngine,
    is_native_russian_model,
    mask_code_safe,
    unmask_code_safe,
)


class InMemoryKeyring:
    """In-memory keyring test double preventing Windows Credential Manager mutation."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _make_wav_bytes(*, duration_sec: float = 1.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_sec * sample_rate))
    return buf.getvalue()


def _init_project_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo_dir), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "t@omniai.local"], check=True, capture_output=True)
    (repo_dir / "AGENTS.md").write_text("# Media Repo\n", encoding="utf-8")
    (repo_dir / ".env").write_text("SECRET=123\n", encoding="utf-8")
    (repo_dir / "clips").mkdir()
    (repo_dir / "clips" / "demo.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42FAKEVIDEO")
    subprocess.run(["git", "-C", str(repo_dir), "add", "AGENTS.md", "clips/demo.mp4"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", "init"], check=True, capture_output=True)


def test_code_safe_masking_and_restoration() -> None:
    """Fenced code, inline code, URLs, Win/POSIX paths, JSON keys, and @-tags stay intact."""
    raw = (
        "Привет, проверь функцию `process_data` по пути C:\\dev\\OmniAI-Hub\\main.py "
        "и конфиг /etc/nginx/site.conf, а также URL https://api.omniai.local/v1?q=тест.\n"
        "Используй @skill:code-review, @obsidian:Arch/Design.md и @file:backend/app/main.py.\n"
        'Передай {"user_name": "Анна", "retry_count": 3} внутрь блока:\n'
        "```python\ndef мир():\n    return 'не переводить!'\n```\n"
    )
    masked = mask_code_safe(raw)

    assert "⟦T0⟧" in masked.masked_text
    assert "`process_data`" not in masked.masked_text
    assert "C:\\dev\\OmniAI-Hub\\main.py" not in masked.masked_text
    assert "/etc/nginx/site.conf" not in masked.masked_text
    assert "https://api.omniai.local/v1?q=тест" not in masked.masked_text
    assert "@skill:code-review" not in masked.masked_text
    assert "@obsidian:Arch/Design.md" not in masked.masked_text
    assert "@file:backend/app/main.py" not in masked.masked_text
    assert '"user_name"' not in masked.masked_text
    assert "def мир()" not in masked.masked_text
    assert "Привет, проверь функцию" in masked.masked_text

    # Simulate external translator shifting case or padding around placeholder
    simulated_en = (
        masked.masked_text.replace("Привет, проверь функцию", "Hello, check function")
        .replace("⟦T0⟧", "⟦ t0 ⟧")
    )
    restored = unmask_code_safe(simulated_en, masked.placeholders)

    assert "Hello, check function" in restored
    assert "`process_data`" in restored
    assert "C:\\dev\\OmniAI-Hub\\main.py" in restored
    assert "/etc/nginx/site.conf" in restored
    assert "https://api.omniai.local/v1?q=тест" in restored
    assert "@skill:code-review" in restored
    assert "@obsidian:Arch/Design.md" in restored
    assert "@file:backend/app/main.py" in restored
    assert '"user_name"' in restored
    assert '"retry_count"' in restored
    assert "```python\ndef мир():\n    return 'не переводить!'\n```" in restored


def test_native_russian_model_detection() -> None:
    gigachat = ProviderModel(
        id="gigachat/GigaChat-Pro",
        provider_id="gigachat",
        model_slug="GigaChat-Pro",
        display_name="GigaChat Pro",
        cost_tier=CostTier.CHEAP_API,
        modalities=["text"],
        context_window=32000,
        max_output_tokens=4096,
        currency="RUB",
        billing_unit="per_1m_tokens",
        input_price=1.0,
        output_price=1.0,
        unit_price=0.0,
        role_tags=["russian_native"],
        supported_categories=[1],
        latency_class="fast",
        enabled=True,
    )
    yandex = gigachat.model_copy(
        update={
            "id": "yandex/yandexgpt-pro",
            "provider_id": "yandex",
            "model_slug": "yandexgpt-pro",
            "display_name": "YandexGPT Pro",
            "role_tags": [],
            "native_language": "ru",
        }
    )
    gpt4o = gigachat.model_copy(
        update={
            "id": "openai/gpt-4o",
            "provider_id": "openai",
            "model_slug": "gpt-4o",
            "display_name": "GPT-4o",
            "role_tags": ["general"],
            "native_language": None,
        }
    )
    assert is_native_russian_model("gigachat", gigachat) is True
    assert is_native_russian_model("yandex", yandex) is True
    assert is_native_russian_model("openai", gpt4o) is False


def test_translator_settings_endpoints_and_offline_fallback(tmp_path: Path) -> None:
    """Verify triple-engine config persistence, Keyring-only secret safety, and graceful offline fallback."""
    data_dir = tmp_path / "hub_data"
    keyring = InMemoryKeyring()
    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"], environ={})
    app = create_app(settings=settings, keyring_backend=keyring)
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r0 = client.get("/api/v1/system/translator", headers=headers)
        assert r0.status_code == 200
        status0 = r0.json()
        assert status0["enabled"] is False
        assert status0["engine"] == "external"
        assert status0["local_llm_ready"] is False
        assert "В разработке" in status0["local_llm_status"]

        # Reject locked local_llm slot cleanly
        r_bad = client.put(
            "/api/v1/system/translator",
            headers=headers,
            json={"engine": "local_llm"},
        )
        assert r_bad.status_code == 400

        # Persist offline_cpu + Yandex secret strictly in Keyring
        r_upd = client.put(
            "/api/v1/system/translator",
            headers=headers,
            json={
                "enabled": True,
                "engine": "offline_cpu",
                "external_provider": "yandex",
                "round_trip": True,
                "yandex_api_key": "ya-super-secret-token-xyz",
            },
        )
        assert r_upd.status_code == 200
        body = r_upd.json()
        assert body["enabled"] is True
        assert body["engine"] == "offline_cpu"
        assert body["external_provider"] == "yandex"
        assert body["round_trip"] is True
        assert body["has_yandex_key"] is True

        cfg_yaml = (data_dir / "config.yaml").read_text(encoding="utf-8")
        assert "ya-super-secret-token-xyz" not in cfg_yaml
        assert "offline_cpu" in cfg_yaml

        # Exercise offline fallback + external offline resilience via translator service
        translator = app.state.container.translator_service

        async def _boom(*_args: Any, **_kwargs: Any) -> str:
            raise httpx.ConnectError("offline network")

        translator._external_translate_override = _boom  # type: ignore[method-assign]
        res_ext = asyncio.run(
            translator.translate_code_safe(
                "Исправь ошибку в файле `routes_chat.py`",
                direction="ru->en",
                engine=TranslatorEngine.EXTERNAL,
                external_provider=ExternalTranslatorProvider.GOOGLE,
            )
        )
        # Even when override raised or fallback ran, placeholders stayed 100% preserved
        assert res_ext.used_fallback is True
        assert "`routes_chat.py`" in res_ext.translated_text

        res_cpu = asyncio.run(
            translator.translate_code_safe(
                "Сделай рефакторинг `hello_fn` в @file:backend/app/main.py",
                direction="ru->en",
                engine=TranslatorEngine.OFFLINE_CPU,
            )
        )
        assert "Refactor" in res_cpu.translated_text or "refactor" in res_cpu.translated_text
        assert "`hello_fn`" in res_cpu.translated_text
        assert "@file:backend/app/main.py" in res_cpu.translated_text


def test_chat_translation_skips_gigachat_and_translates_round_trip(tmp_path: Path) -> None:
    """Auto RU->EN translates non-RU models with round-trip RU restore and skips GigaChat/native RU."""
    data_dir = tmp_path / "hub_data"
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:gigachat", "dummy-gigachat-token")

    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"], environ={})
    app = create_app(settings=settings, keyring_backend=keyring)
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        container = app.state.container

        seen_prompts: list[tuple[str, str]] = []
        providers_list = asyncio.run(container.registry.list_providers())
        orig_mock_adapter = container.registry.resolve_adapter(
            next(p for p in providers_list if p.id == "mock")
        )
        orig_direct_adapter = container.registry.resolve_adapter(
            next(p for p in providers_list if p.id == "gigachat")
        )
        assert orig_mock_adapter is not None
        assert orig_direct_adapter is not None

        # Intercept mock & gigachat stream_chat to avoid network calls and capture exact upstream prompts
        async def _capture_stream_chat(provider: Any, model_slug: str, messages: list[dict[str, str]]) -> Any:
            from app.providers.base import StreamChunk

            user_msg = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
            seen_prompts.append((provider.id, user_msg))
            yield StreamChunk(
                delta_text="Done! Here is the updated code:\n```python\nprint('keep_code')\n```\nCheck @file:app.py",
                prompt_tokens=20,
                completion_tokens=16,
            )

        orig_mock_adapter.stream_chat = _capture_stream_chat  # type: ignore[method-assign]
        orig_direct_adapter.stream_chat = _capture_stream_chat  # type: ignore[method-assign]

        async def _fake_external(text: str, src: str, tgt: str, _prov: Any) -> str:
            if src == "ru" and tgt == "en":
                return text.replace("Исправь баг", "Fix the bug").replace(" в ", " in ")
            return text.replace("Done! Here is the updated", "Готово! Вот обновлённый").replace(
                "Check", "Проверь"
            )

        container.translator_service._external_translate_override = _fake_external

        client.put(
            "/api/v1/system/translator",
            headers=headers,
            json={"enabled": True, "engine": "external", "external_provider": "google", "round_trip": True},
        )

        # 1. Send to non-Russian model (mock/mock-fast) -> translated RU->EN and back EN->RU preserving code
        ru_prompt = "Исправь баг в `calc()` по пути C:\\work\\app.py"
        r1 = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "prompt": ru_prompt,
                "explicit_provider_id": "mock",
                "explicit_model_id": "mock/mock-fast",
            },
        )
        assert r1.status_code == 202
        acc1 = r1.json()
        assert acc1["receipt"]["translation_applied"] is True
        assert acc1["receipt"]["translation_round_trip"] is True
        assert acc1["receipt"]["translation_tokens_saved"] > 0

        # Allow background task to complete
        import time

        for _ in range(30):
            conv = client.get(f"/api/v1/conversations/{acc1['conversation_id']}", headers=headers).json()
            asst = next((m for m in conv["messages"] if m["id"] == acc1["message_id"]), None)
            if asst and asst["content"]:
                break
            time.sleep(0.05)

        assert seen_prompts
        assert seen_prompts[-1][0] == "mock"
        assert "Fix the bug" in seen_prompts[-1][1]
        assert "`calc()`" in seen_prompts[-1][1]
        assert "C:\\work\\app.py" in seen_prompts[-1][1]

        conv = client.get(f"/api/v1/conversations/{acc1['conversation_id']}", headers=headers).json()
        user_saved = next(m for m in conv["messages"] if m["role"] == "user")
        asst_saved = next(m for m in conv["messages"] if m["id"] == acc1["message_id"])
        assert user_saved["content"] == ru_prompt
        assert "Готово!" in asst_saved["content"]
        assert "```python\nprint('keep_code')\n```" in asst_saved["content"]
        assert "@file:app.py" in asst_saved["content"]
        assert asst_saved["receipt"]["translation_applied"] is True

        # 2. Send to GigaChat (native Russian model) -> translator automatically skips!
        giga_prompt = "Объясни работу асинхронных очередей в Python"
        r2 = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "prompt": giga_prompt,
                "explicit_provider_id": "gigachat",
                "explicit_model_id": "gigachat/GigaChat-Max",
            },
        )
        assert r2.status_code == 202
        acc2 = r2.json()
        rec2 = acc2["receipt"]
        assert rec2["provider_id"] == "gigachat"
        assert rec2["translation_applied"] is False
        assert rec2["translation_skipped_reason"] == "native_russian_model"

        for _ in range(30):
            if any(p_id == "gigachat" for p_id, _ in seen_prompts):
                break
            time.sleep(0.05)

        assert ("gigachat", giga_prompt) in seen_prompts


def test_media_transcribe_audio_video_subprocess_and_temp_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify POST /api/v1/media/transcribe for audio, missing ffmpeg error, mocked video subprocess, and temp cleanup."""
    repo_dir = tmp_path / "media_repo"
    _init_project_repo(repo_dir)
    data_dir = tmp_path / "hub_data"

    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    created_tmp_dirs: list[Path] = []

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        orig_runtime_transcribe = app.state.container.media_transcriber.transcribe

        async def _runtime_tracked(**kwargs: Any) -> Any:
            return await orig_runtime_transcribe(track_temp_dir=created_tmp_dirs, **kwargs)

        monkeypatch.setattr(app.state.container.media_transcriber, "transcribe", _runtime_tracked)

        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "media-proj", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        # 1. Unsupported format fails 400
        r_bad = client.post(
            "/api/v1/media/transcribe",
            headers=headers,
            files={"file": ("notes.txt", b"hello", "text/plain")},
            data={"engine": "mock"},
        )
        assert r_bad.status_code == 400

        # 2. Path traversal blocked by SafePathResolver
        r_trav = client.post(
            "/api/v1/media/transcribe",
            headers=headers,
            json={"project_id": project_id, "path": ".env", "engine": "mock"},
        )
        assert r_trav.status_code in (400, 403)

        # 3. Valid audio WAV upload succeeds with segments and cleans up temp dir
        wav_bytes = _make_wav_bytes(duration_sec=2.0)
        r_wav = client.post(
            "/api/v1/media/transcribe",
            headers=headers,
            files={"file": ("voice_memo.wav", wav_bytes, "audio/wav")},
            data={"engine": MediaTranscribeEngine.MOCK.value, "language": "ru"},
        )
        assert r_wav.status_code == 200
        wav_res = r_wav.json()
        assert wav_res["text"]
        assert wav_res["duration_sec"] == pytest.approx(2.0, abs=0.2)
        assert wav_res["engine_used"] == "mock"
        assert len(wav_res["segments"]) >= 2
        assert all({"start", "end", "text"} <= set(s.keys()) for s in wav_res["segments"])
        assert created_tmp_dirs and not created_tmp_dirs[-1].exists()

        # 4. Video file when ffmpeg is absent returns clear 422 FFMPEG_NOT_FOUND + cleans up temp dir
        monkeypatch.setattr("shutil.which", lambda _name: None)
        r_no_ffmpeg = client.post(
            "/api/v1/media/transcribe",
            headers=headers,
            files={"file": ("meeting.mp4", b"FAKE_MP4_DATA", "video/mp4")},
            data={"engine": "mock"},
        )
        assert r_no_ffmpeg.status_code == 422
        assert "ffmpeg" in r_no_ffmpeg.json()["message"].lower()
        assert created_tmp_dirs and not created_tmp_dirs[-1].exists()

        # 5. Video file from active project with mocked ffmpeg subprocess extracts 16 kHz mono WAV & cleans up
        recorded_ffmpeg_args: list[tuple[Any, ...]] = []

        class _FakeFfmpegProc:
            returncode = 0

            async def communicate(self) -> tuple[bytes, bytes]:
                return b"", b""

            def kill(self) -> None:
                pass

        async def _fake_subprocess_exec(*args: Any, **_kwargs: Any) -> _FakeFfmpegProc:
            recorded_ffmpeg_args.append(args)
            out_wav = Path(str(args[-1]))
            out_wav.write_bytes(_make_wav_bytes(duration_sec=3.0, sample_rate=16000))
            return _FakeFfmpegProc()

        monkeypatch.setattr("shutil.which", lambda name: "C:\\tools\\ffmpeg.exe" if name == "ffmpeg" else None)
        monkeypatch.setattr("asyncio.create_subprocess_exec", _fake_subprocess_exec)

        r_vid = client.post(
            "/api/v1/media/transcribe",
            headers=headers,
            json={"project_id": project_id, "path": "clips/demo.mp4", "engine": "mock"},
        )
        assert r_vid.status_code == 200
        vid_res = r_vid.json()
        assert vid_res["duration_sec"] == pytest.approx(3.0, abs=0.2)
        assert "демо" in vid_res["text"].lower() or "demo.mp4" in vid_res["text"]
        assert len(vid_res["segments"]) >= 2
        assert recorded_ffmpeg_args
        flat_args = [str(a) for a in recorded_ffmpeg_args[0]]
        assert "-ar" in flat_args and "16000" in flat_args and "-ac" in flat_args and "1" in flat_args
        assert created_tmp_dirs and not created_tmp_dirs[-1].exists()
