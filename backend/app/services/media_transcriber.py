# ruff: noqa: RUF001
"""Audio and video transcription service via ffmpeg + cloud_free (Groq/Gemini) / local_cpu (faster-whisper) / mock."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import importlib
import importlib.util
import json
import shutil
import tempfile
import wave
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from app.core.database import DatabaseManager
from app.core.security import PathSecurityError, SafePathResolver, SecretRedactor, SecretVault
from app.network.proxy_router import ProxyConfigError, ProxyRouter
from app.projects.project_service import ProjectService

SUPPORTED_AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".ogg", ".m4a"})
SUPPORTED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm"})
SUPPORTED_MEDIA_EXTENSIONS = SUPPORTED_AUDIO_EXTENSIONS | SUPPORTED_VIDEO_EXTENSIONS
MAX_MEDIA_UPLOAD_BYTES = 150 * 1024 * 1024  # 150 MB

_MIME_BY_EXT: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}


class MediaTranscribeEngine(StrEnum):
    CLOUD_FREE = "cloud_free"
    LOCAL_CPU = "local_cpu"
    MOCK = "mock"


class UnsupportedMediaError(ValueError):
    """Raised when the uploaded or referenced file extension is unsupported."""


class FfmpegMissingError(RuntimeError):
    """Raised when video audio extraction is needed and ffmpeg binary is missing from PATH."""


class LocalWhisperUnavailableError(RuntimeError):
    """Raised when local_cpu engine is chosen without faster-whisper installed."""


class MediaAuthMissingError(RuntimeError):
    """Raised when cloud_free transcription lacks both Groq and Gemini API keys."""


class MediaProcessingError(RuntimeError):
    """Raised when ffmpeg or transcription API execution fails."""


class TranscriptSegment(BaseModel):
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    text: str


class MediaTranscribeResponse(BaseModel):
    text: str
    segments: list[TranscriptSegment] = Field(default_factory=list)
    duration_sec: float = Field(default=0.0, ge=0.0)
    engine_used: str


class MediaStatusResponse(BaseModel):
    ffmpeg_available: bool
    ffmpeg_path: str | None = None
    faster_whisper_available: bool
    groq_key_configured: bool
    gemini_key_configured: bool
    mock_enabled: bool


def _sanitize_media_filename(raw_name: str | None) -> str:
    base = Path(raw_name or "upload.wav").name.strip()
    if not base:
        base = "upload.wav"
    ext = Path(base).suffix.lower()
    if ext not in SUPPORTED_MEDIA_EXTENSIONS:
        raise UnsupportedMediaError(
            f"Неподдерживаемый формат файла {ext or '(без расширения)'!r}. "
            f"Разрешены: {', '.join(sorted(SUPPORTED_MEDIA_EXTENSIONS))}."
        )
    safe_stem = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in Path(base).stem)
    safe_stem = safe_stem[:64] or "media"
    return f"{safe_stem}{ext}"


def _read_wav_duration(wav_path: Path) -> float | None:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0 and frames >= 0:
                return round(frames / float(rate), 3)
    except Exception:
        return None
    return None


def _parse_gemini_transcript_json(raw_text: str, *, fallback_duration: float) -> tuple[str, list[TranscriptSegment], float]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        text = cleaned or "[Пустая расшифровка]"
        seg = TranscriptSegment(start=0.0, end=max(0.5, fallback_duration), text=text)
        return text, [seg], max(0.5, fallback_duration)

    if isinstance(parsed, dict):
        raw_segs = parsed.get("segments") or []
        segments: list[TranscriptSegment] = []
        if isinstance(raw_segs, list):
            for s in raw_segs:
                if not isinstance(s, dict):
                    continue
                seg_text = str(s.get("text") or "").strip()
                if not seg_text:
                    continue
                start = max(0.0, float(s.get("start") or 0.0))
                end = max(start, float(s.get("end") or start + 1.0))
                segments.append(TranscriptSegment(start=round(start, 2), end=round(end, 2), text=seg_text))
        full_text = str(parsed.get("text") or "").strip()
        if not full_text and segments:
            full_text = " ".join(s.text for s in segments)
        dur = float(parsed.get("duration_sec") or (segments[-1].end if segments else fallback_duration))
        if not segments and full_text:
            segments.append(TranscriptSegment(start=0.0, end=max(0.5, round(dur, 2)), text=full_text))
        return full_text, segments, max(0.0, round(dur, 2))

    text = str(parsed)
    return text, [TranscriptSegment(start=0.0, end=max(0.5, fallback_duration), text=text)], max(0.5, fallback_duration)


def _transcribe_faster_whisper_sync(
    audio_path: Path,
    *,
    language: str | None,
) -> tuple[str, list[TranscriptSegment], float]:
    fw_mod = importlib.import_module("faster_whisper")
    model = fw_mod.WhisperModel("small", device="cpu", compute_type="int8")
    lang_arg = language if (language and language.lower() != "auto") else None
    raw_segments, info = model.transcribe(str(audio_path), language=lang_arg)
    segments: list[TranscriptSegment] = []
    texts: list[str] = []
    for seg in raw_segments:
        seg_text = str(getattr(seg, "text", "") or "").strip()
        if not seg_text:
            continue
        start = round(float(getattr(seg, "start", 0.0) or 0.0), 2)
        end = round(float(getattr(seg, "end", start) or start), 2)
        segments.append(TranscriptSegment(start=start, end=end, text=seg_text))
        texts.append(seg_text)
    duration = float(getattr(info, "duration", 0.0) or (segments[-1].end if segments else 0.0))
    return " ".join(texts).strip(), segments, round(duration, 2)


class MediaTranscriberService:
    """Extracts 16 kHz mono WAV tracks from video via ffmpeg and transcribes audio cleanly."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        vault: SecretVault,
        redactor: SecretRedactor,
        proxy_router: ProxyRouter,
        project_service: ProjectService,
        enable_mock: bool = False,
    ) -> None:
        self._db = db
        self._vault = vault
        self._redactor = redactor
        self._proxy_router = proxy_router
        self._project_service = project_service
        self._enable_mock = enable_mock

    async def _get_provider_secret(self, provider_id: str) -> str | None:
        secret_ref = f"keyring://OmniAIHub/provider:{provider_id}"
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            if row is not None and row["secret_ref"]:
                secret_ref = str(row["secret_ref"])
        finally:
            await conn.close()
        try:
            secret = self._vault.get_secret(secret_ref)
        except Exception:
            secret = None
        if secret:
            self._redactor.register_secret(secret, hint=f"provider:{provider_id}")
        return secret

    async def get_status(self) -> MediaStatusResponse:
        ffmpeg_path = shutil.which("ffmpeg")
        fw_avail = importlib.util.find_spec("faster_whisper") is not None
        groq_key = await self._get_provider_secret("groq")
        gemini_key = await self._get_provider_secret("gemini")
        return MediaStatusResponse(
            ffmpeg_available=ffmpeg_path is not None,
            ffmpeg_path=ffmpeg_path,
            faster_whisper_available=fw_avail,
            groq_key_configured=bool(groq_key),
            gemini_key_configured=bool(gemini_key),
            mock_enabled=self._enable_mock,
        )

    async def _extract_video_audio_16k_mono(self, video_path: Path, output_wav: Path) -> Path:
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise FfmpegMissingError(
                "Локальный бинарник ffmpeg не найден в PATH. Установите ffmpeg "
                "(например: winget install Gyan.FFmpeg) или загрузите аудиофайл (.mp3, .wav, .ogg, .m4a)."
            )

        proc = await asyncio.create_subprocess_exec(
            ffmpeg_bin,
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(output_wav),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _stdout, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=120.0)
        except TimeoutError as exc:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.communicate()
            raise MediaProcessingError("ffmpeg превысил лимит времени 120 сек при извлечении аудио.") from exc

        if proc.returncode != 0 or not output_wav.is_file():
            err_text = stderr_bytes.decode("utf-8", errors="replace").strip()[-400:]
            raise MediaProcessingError(
                f"ffmpeg завершился с ошибкой (код {proc.returncode}): {err_text or 'неизвестная ошибка'}"
            )
        return output_wav

    async def _resolve_client(self, provider_id: str) -> tuple[httpx.AsyncClient, bool]:
        try:
            clients = await self._proxy_router.get_clients_for_provider(provider_id, timeout_sec=90.0)
            if clients:
                return clients[0].client, False
        except ProxyConfigError:
            pass
        return httpx.AsyncClient(timeout=90.0, trust_env=False), True

    async def _transcribe_groq_whisper(
        self,
        audio_path: Path,
        *,
        api_key: str,
        language: str | None,
    ) -> MediaTranscribeResponse:
        client, owns_client = await self._resolve_client("groq")
        try:
            audio_bytes = audio_path.read_bytes()
            mime = _MIME_BY_EXT.get(audio_path.suffix.lower(), "application/octet-stream")
            data: dict[str, Any] = {
                "model": "whisper-large-v3-turbo",
                "response_format": "verbose_json",
                "timestamp_granularities[]": "segment",
            }
            if language and language.lower() != "auto":
                data["language"] = language.lower()
            resp = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {api_key}"},
                files={"file": (audio_path.name, audio_bytes, mime)},
                data=data,
            )
            if resp.status_code >= 400:
                safe = self._redactor.redact(resp.text[:300])
                raise MediaProcessingError(f"Groq Whisper вернул HTTP {resp.status_code}: {safe}")
            payload = resp.json()
        finally:
            if owns_client:
                await client.aclose()

        raw_segs = payload.get("segments") or []
        segments = [
            TranscriptSegment(
                start=round(float(s.get("start") or 0.0), 2),
                end=round(float(s.get("end") or 0.0), 2),
                text=str(s.get("text") or "").strip(),
            )
            for s in raw_segs
            if isinstance(s, dict) and str(s.get("text") or "").strip()
        ]
        full_text = str(payload.get("text") or "").strip()
        duration = float(payload.get("duration") or (segments[-1].end if segments else 0.0))
        if not segments and full_text:
            segments.append(TranscriptSegment(start=0.0, end=max(0.5, round(duration, 2)), text=full_text))
        return MediaTranscribeResponse(
            text=full_text,
            segments=segments,
            duration_sec=max(0.0, round(duration, 2)),
            engine_used="cloud_free:groq-whisper-large-v3-turbo",
        )

    async def _transcribe_gemini_flash(
        self,
        audio_path: Path,
        *,
        api_key: str,
        language: str | None,
    ) -> MediaTranscribeResponse:
        client, owns_client = await self._resolve_client("gemini")
        try:
            audio_bytes = audio_path.read_bytes()
            b64_data = base64.b64encode(audio_bytes).decode("ascii")
            mime = _MIME_BY_EXT.get(audio_path.suffix.lower(), "audio/wav")
            lang_hint = (
                f"Expected primary language: {language}."
                if (language and language.lower() != "auto")
                else "Detect spoken language automatically (preserve Russian/English naturally)."
            )
            prompt = (
                f"Transcribe the provided audio accurately into text with sentence/phrase timestamps. {lang_hint} "
                'Return strictly JSON: {"duration_sec": number, "text": "full transcript", '
                '"segments": [{"start": 0.0, "end": 2.5, "text": "..."}]}.'
            )
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.5-flash:generateContent?key={api_key}"
            )
            resp = await client.post(
                url,
                json={
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt},
                                {"inlineData": {"mimeType": mime, "data": b64_data}},
                            ]
                        }
                    ],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
            )
            if resp.status_code >= 400:
                safe = self._redactor.redact(resp.text[:300])
                raise MediaProcessingError(f"Gemini Flash вернул HTTP {resp.status_code}: {safe}")
            data = resp.json()
        finally:
            if owns_client:
                await client.aclose()

        candidates = data.get("candidates") or []
        raw_out = ""
        if candidates and isinstance(candidates[0], dict):
            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_out = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
        wav_dur = _read_wav_duration(audio_path) or 3.0
        full_text, segments, duration = _parse_gemini_transcript_json(
            raw_out,
            fallback_duration=wav_dur,
        )
        return MediaTranscribeResponse(
            text=full_text,
            segments=segments,
            duration_sec=duration,
            engine_used="cloud_free:gemini-2.5-flash",
        )

    async def transcribe(
        self,
        *,
        engine: MediaTranscribeEngine = MediaTranscribeEngine.CLOUD_FREE,
        language: str | None = "auto",
        upload_filename: str | None = None,
        upload_bytes: bytes | None = None,
        project_id: str | None = None,
        rel_path: str | None = None,
        track_temp_dir: list[Path] | None = None,
    ) -> MediaTranscribeResponse:
        """Transcribe uploaded bytes or a SafePathResolver project file and clean up all temp files."""
        tmp_dir = Path(tempfile.mkdtemp(prefix="omniai_media_"))
        if track_temp_dir is not None:
            track_temp_dir.append(tmp_dir)
        try:
            source_path: Path
            source_display_name: str
            is_video = False

            if upload_bytes is not None:
                if len(upload_bytes) == 0:
                    raise UnsupportedMediaError("Загруженный медиафайл пуст.")
                if len(upload_bytes) > MAX_MEDIA_UPLOAD_BYTES:
                    raise UnsupportedMediaError(
                        "Размер загружаемого файла превышает лимит 150 МБ."
                    )
                safe_name = _sanitize_media_filename(upload_filename)
                source_display_name = Path(upload_filename or safe_name).name
                source_path = tmp_dir / f"{uuid4().hex[:8]}_{safe_name}"
                source_path.write_bytes(upload_bytes)
                is_video = source_path.suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS
            elif rel_path:
                target_project = (
                    await self._project_service.get_project(project_id)
                    if project_id
                    else await self._project_service.get_active_project()
                )
                if target_project is None:
                    raise FileNotFoundError(
                        f"Проект {project_id!r} не найден." if project_id else "Активный проект не выбран."
                    )
                resolver = SafePathResolver(base_dir=Path(target_project.root_path))
                resolved = resolver.resolve(rel_path, must_exist=True)
                if not resolved.is_file():
                    raise FileNotFoundError(f"Файл {rel_path!r} не найден в проекте.")
                if resolved.name.lower() == ".env" or ".git" in resolved.parts:
                    raise PathSecurityError(f"Доступ к защищённому файлу {rel_path!r} запрещён.")
                ext = resolved.suffix.lower()
                if ext not in SUPPORTED_MEDIA_EXTENSIONS:
                    raise UnsupportedMediaError(
                        f"Неподдерживаемый формат файла {ext or '(без расширения)'!r}. "
                        f"Разрешены: {', '.join(sorted(SUPPORTED_MEDIA_EXTENSIONS))}."
                    )
                if resolved.stat().st_size > MAX_MEDIA_UPLOAD_BYTES:
                    raise UnsupportedMediaError("Размер файла проекта превышает лимит 150 МБ.")
                source_display_name = resolved.name
                source_path = resolved
                is_video = ext in SUPPORTED_VIDEO_EXTENSIONS
            else:
                raise UnsupportedMediaError("Необходимо передать файл (file) или путь в проекте (project_id + path).")

            audio_path = source_path
            extracted_from_video = False
            if is_video:
                extracted_wav = tmp_dir / "extracted_16k_mono.wav"
                audio_path = await self._extract_video_audio_16k_mono(source_path, extracted_wav)
                extracted_from_video = True

            if engine == MediaTranscribeEngine.MOCK:
                wav_dur = _read_wav_duration(audio_path)
                file_size = audio_path.stat().st_size if audio_path.exists() else 0
                duration = wav_dur if (wav_dur and wav_dur > 0.0) else max(
                    2.4, min(60.0, round(file_size / 16000.0, 2) or 4.2)
                )
                mid = round(duration / 2.0, 2)
                origin_label = "извлечённой из видео дорожки" if extracted_from_video else "аудиозаписи"
                seg1_text = f"Тестовая расшифровка {origin_label} ({source_display_name})."
                seg2_text = (
                    "Все ключевые фрагменты речи распознаны и синхронизированы с таймкодами."
                )
                segments = [
                    TranscriptSegment(start=0.0, end=mid, text=seg1_text),
                    TranscriptSegment(start=mid, end=round(duration, 2), text=seg2_text),
                ]
                return MediaTranscribeResponse(
                    text=f"{seg1_text} {seg2_text}",
                    segments=segments,
                    duration_sec=round(duration, 2),
                    engine_used="mock",
                )

            if engine == MediaTranscribeEngine.LOCAL_CPU:
                if importlib.util.find_spec("faster_whisper") is None:
                    raise LocalWhisperUnavailableError(
                        "Модуль faster-whisper не установлен в локальном окружении (.venv). "
                        "Установите faster-whisper или выберите «Облачный Whisper / Gemini»."
                    )
                text, segments, duration = await asyncio.to_thread(
                    _transcribe_faster_whisper_sync,
                    audio_path,
                    language=language,
                )
                return MediaTranscribeResponse(
                    text=text,
                    segments=segments,
                    duration_sec=duration,
                    engine_used="local_cpu:faster-whisper-small",
                )

            # cloud_free: prefer Groq Whisper (ultra-fast turbo), then Gemini Flash
            groq_key = await self._get_provider_secret("groq")
            if groq_key:
                return await self._transcribe_groq_whisper(
                    audio_path,
                    api_key=groq_key,
                    language=language,
                )

            gemini_key = await self._get_provider_secret("gemini")
            if gemini_key:
                return await self._transcribe_gemini_flash(
                    audio_path,
                    api_key=gemini_key,
                    language=language,
                )

            raise MediaAuthMissingError(
                "Не настроен API-ключ для бесплатного облачного Whisper (Groq) или Gemini. "
                "Добавьте ключ Gemini в Настройках -> Провайдеры или переключитесь на Офлайн CPU."
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
