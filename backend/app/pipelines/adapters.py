# ruff: noqa: RUF001
"""Offline deterministic MockPipelineRunner + local/cloud engine probes & quality gates."""

from __future__ import annotations

import hashlib
import html
import io
import math
import re
import shutil
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.models import ProviderStatus
from app.core.security import PathSecurityError, SafePathResolver, SecretVault
from app.memory.obsidian_search import ObsidianSearchService

_CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Е": "E", "Ё": "Yo",
    "Ж": "Zh", "З": "Z", "И": "I", "Й": "Y", "К": "K", "Л": "L", "М": "M",
    "Н": "N", "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "У": "U",
    "Ф": "F", "Х": "Kh", "Ц": "Ts", "Ч": "Ch", "Ш": "Sh", "Щ": "Shch",
    "Ъ": "", "Ы": "Y", "Ь": "", "Э": "E", "Ю": "Yu", "Я": "Ya",
}

_CLICHE_PATTERNS: tuple[str, ...] = (
    "в современном мире",
    "подводя итог",
    "неотъемлемой частью",
    "в заключение стоит отметить",
    "играет ключевую роль",
    "in today's fast-paced world",
    "in conclusion",
)


def _to_pdf_ascii(text: str) -> str:
    translit = "".join(_CYR_TO_LAT.get(ch, ch) for ch in text)
    ascii_only = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in translit)
    return ascii_only.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def normalize_tts_text(raw_text: str, language: str = "ru") -> str:
    """Normalize common dates, percentages, and abbreviations for TTS synthesis."""
    text = raw_text.strip()
    if language == "ru":
        text = re.sub(r"(\d+)\s*%", r"\1 процентов", text)
        text = re.sub(r"(\d{4})\s*г\.", r"\1 года", text)
        text = re.sub(r"\bAPI\b", "эй-пи-ай", text)
        text = re.sub(r"\bTTS\b", "ти-ти-эс", text)
    else:
        text = re.sub(r"(\d+)\s*%", r"\1 percent", text)
    return re.sub(r"\s+", " ", text).strip()


def split_semantic_chunks(text: str, max_chars: int = 320) -> list[str]:
    """Split text at sentence/clause boundaries without exceeding max_chars."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return [text[:max_chars]] if text else []
    chunks: list[str] = []
    buf = ""
    for sent in sentences:
        if len(sent) > max_chars:
            if buf:
                chunks.append(buf)
                buf = ""
            for i in range(0, len(sent), max_chars):
                chunks.append(sent[i : i + max_chars].strip())
            continue
        candidate = f"{buf} {sent}".strip() if buf else sent
        if len(candidate) <= max_chars:
            buf = candidate
        else:
            if buf:
                chunks.append(buf)
            buf = sent
    if buf:
        chunks.append(buf)
    return chunks


def generate_valid_wav_bytes(
    seed_text: str,
    *,
    mode: str = "tts",
    bpm: int = 108,
    speed: float = 1.0,
    sample_rate: int = 22050,
) -> tuple[bytes, dict[str, Any]]:
    """Synthesize a genuine 16-bit mono PCM WAV file via Python stdlib wave/math."""
    digest = hashlib.sha256(seed_text.encode("utf-8", errors="replace")).digest()
    if mode == "music":
        beat_sec = 60.0 / max(60, min(bpm, 180))
        duration_sec = round(min(4.8, max(2.4, beat_sec * 4)), 2)
    else:
        base_dur = 1.4 + min(2.6, len(seed_text) / 65.0)
        duration_sec = round(max(1.2, min(4.5, base_dur / max(0.7, min(1.4, speed)))), 2)

    total_frames = int(sample_rate * duration_sec)
    amplitude = 14000.0  # ~ -7.4 dBFS peak ceiling (well below -0.5 dBFS)

    # Build harmonic frequencies seeded deterministically by text
    scale = [220.0, 246.94, 261.63, 293.66, 329.63, 392.0, 440.0]
    base_freq = scale[digest[0] % len(scale)]

    samples = bytearray()
    sum_sq = 0.0
    peak_abs = 0

    for i in range(total_frames):
        t = i / sample_rate
        # Smooth attack/release envelope at track edges
        edge_env = min(1.0, t / 0.04, (duration_sec - t) / 0.06)
        if mode == "music":
            step = int((t * bpm / 60.0) * 2) % 4
            chord_mult = (1.0, 1.25, 1.5, 1.1875)[step]
            f0 = base_freq * chord_mult
            pulse = 0.55 + 0.45 * math.sin(2.0 * math.pi * (bpm / 60.0) * t)
            raw = (
                0.55 * math.sin(2.0 * math.pi * f0 * t)
                + 0.25 * math.sin(2.0 * math.pi * (f0 * 1.5) * t)
                + 0.15 * math.sin(2.0 * math.pi * (f0 * 0.5) * t)
            ) * pulse
        else:
            # Prosody-like syllable modulation envelope
            phrase_gate = 0.45 + 0.55 * abs(math.sin(2.0 * math.pi * (1.8 * speed) * t))
            vibrato = 1.0 + 0.03 * math.sin(2.0 * math.pi * 5.0 * t)
            f0 = (base_freq * 0.85) * vibrato
            raw = (
                0.65 * math.sin(2.0 * math.pi * f0 * t)
                + 0.25 * math.sin(2.0 * math.pi * (f0 * 2.0) * t)
                + 0.10 * math.sin(2.0 * math.pi * (f0 * 3.0) * t)
            ) * phrase_gate

        val = int(max(-32767, min(32767, amplitude * edge_env * raw)))
        abs_val = abs(val)
        if abs_val > peak_abs:
            peak_abs = abs_val
        sum_sq += float(val) * float(val)
        samples.extend(struct.pack("<h", val))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(samples))

    wav_bytes = buf.getvalue()
    rms_norm = math.sqrt(sum_sq / max(1, total_frames)) / 32767.0
    peak_norm = peak_abs / 32767.0
    peak_dbfs = round(20.0 * math.log10(max(1e-6, peak_norm)), 2)
    rms_dbfs = round(20.0 * math.log10(max(1e-6, rms_norm)), 2)

    return wav_bytes, {
        "duration_sec": duration_sec,
        "sample_rate": sample_rate,
        "channels": 1,
        "sample_width_bytes": 2,
        "frames": total_frames,
        "peak_dbfs": peak_dbfs,
        "rms_dbfs": rms_dbfs,
    }


def verify_audio_integrity(wav_bytes: bytes) -> tuple[bool, dict[str, Any]]:
    """Verify RIFF/WAV header, non-zero duration, audible RMS, and non-clipping peak."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)
    except Exception as exc:
        return False, {"error": f"Invalid WAV container: {exc}"}

    if n_frames <= 0 or framerate <= 0 or sampwidth != 2:
        return False, {"error": "Empty or unsupported PCM WAV stream"}

    duration_sec = n_frames / float(framerate)
    sample_count = len(raw) // 2
    if sample_count == 0:
        return False, {"error": "Zero audio samples"}

    values = struct.unpack(f"<{sample_count}h", raw[: sample_count * 2])
    peak_abs = max(abs(v) for v in values)
    rms_norm = math.sqrt(sum(v * v for v in values) / sample_count) / 32767.0
    peak_dbfs = 20.0 * math.log10(max(1e-6, peak_abs / 32767.0))

    ok = duration_sec > 0.1 and rms_norm > 0.005 and peak_dbfs < -0.5
    return ok, {
        "channels": n_channels,
        "sample_rate": framerate,
        "duration_sec": round(duration_sec, 3),
        "rms_norm": round(rms_norm, 4),
        "peak_dbfs": round(peak_dbfs, 2),
    }


def generate_valid_pdf_bytes(title: str, slides: list[dict[str, Any]]) -> bytes:
    """Create a valid PDF 1.4 multi-page binary document without external PDF libraries."""
    page_count = max(1, len(slides))
    # Object layout:
    # 1: Catalog, 2: Pages, 3: Helvetica Font
    # For each slide i (0..N-1): page_obj = 4 + 2*i, content_obj = 5 + 2*i
    objects: list[bytes] = []
    page_refs: list[str] = []
    for idx in range(page_count):
        page_refs.append(f"{4 + 2 * idx} 0 R")

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(page_refs)}] /Count {page_count} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for idx, slide in enumerate(slides):
        page_num = 4 + 2 * idx
        content_num = 5 + 2 * idx
        slide_title = _to_pdf_ascii(str(slide.get("title") or f"Slide {idx + 1}"))[:90]
        bullets = slide.get("bullets") or []
        lines_cmds = [
            "BT",
            "/F1 18 Tf",
            "54 740 Td",
            f"({slide_title}) Tj",
            "/F1 11 Tf",
            "0 -26 Td",
            f"(Deck: {_to_pdf_ascii(title)[:75]} | Slide {idx + 1}/{page_count}) Tj",
            "0 -24 Td",
        ]
        for bullet in bullets[:6]:
            safe_b = _to_pdf_ascii(f"- {bullet}")[:95]
            lines_cmds.append(f"({safe_b}) Tj")
            lines_cmds.append("0 -18 Td")
        lines_cmds.append("ET")
        stream_bytes = "\n".join(lines_cmds).encode("ascii")

        objects.append(
            (
                f"{page_num} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_num} 0 R >>\n"
                f"endobj\n"
            ).encode("ascii")
        )
        objects.append(
            (
                f"{content_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n"
            ).encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def verify_pdf_page_count(pdf_bytes: bytes, expected_pages: int) -> tuple[bool, int]:
    """Validate PDF signature and extract /Count page count."""
    if not pdf_bytes.startswith(b"%PDF-") or b"%%EOF" not in pdf_bytes[-64:]:
        return False, 0
    match = re.search(rb"/Count\s+(\d+)", pdf_bytes)
    if not match:
        return False, 0
    count = int(match.group(1))
    return count == expected_pages and count > 0, count


def render_slides_html(
    *,
    title: str,
    audience: str,
    theme: str,
    slides: list[dict[str, Any]],
) -> str:
    """Build a self-contained interactive HTML5 presentation deck."""
    palettes = {
        "dark-cyber": ("#0b1120", "#111a2e", "#e2e8f0", "#38bdf8", "#1e293b"),
        "minimal-light": ("#f8fafc", "#ffffff", "#0f172a", "#0284c7", "#cbd5e1"),
        "corporate-slate": ("#111827", "#1f2937", "#f3f4f6", "#60a5fa", "#374151"),
    }
    bg, card, fg, accent, border = palettes.get(theme, palettes["dark-cyber"])

    sections_html: list[str] = []
    total = len(slides)
    for idx, slide in enumerate(slides, start=1):
        s_title = html.escape(str(slide.get("title") or f"Слайд {idx}"))
        bullets = "".join(
            f"<li>{html.escape(str(b))}</li>" for b in (slide.get("bullets") or [])
        )
        notes = html.escape(str(slide.get("speaker_notes") or ""))
        active_cls = " active" if idx == 1 else ""
        sections_html.append(
            f'<section class="slide{active_cls}" data-index="{idx - 1}">'
            f'<div class="meta">Слайд {idx} из {total} · {html.escape(audience)}</div>'
            f"<h2>{s_title}</h2>"
            f"<ul>{bullets}</ul>"
            f'<div class="notes"><strong>Заметки спикера:</strong> {notes}</div>'
            f"</section>"
        )

    return (
        "<!doctype html>\n"
        '<html lang="ru"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title>"
        "<style>"
        f"*{('{box-sizing:border-box}')}"
        f"body{{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:{bg};color:{fg};display:flex;flex-direction:column;min-height:100vh;}}"
        f"header{{padding:12px 20px;border-bottom:1px solid {border};display:flex;justify-content:space-between;align-items:center;font-size:13px;}}"
        f"main{{flex:1;display:flex;align-items:center;justify-content:center;padding:24px;}}"
        f".slide{{display:none;width:100%;max-width:860px;background:{card};border:1px solid {border};border-radius:16px;padding:36px;box-shadow:0 20px 50px rgba(0,0,0,.25);}}"
        ".slide.active{display:block;}"
        f".meta{{font-size:12px;color:{accent};text-transform:uppercase;letter-spacing:.06em;margin-bottom:10px;}}"
        "h2{margin:0 0 18px;font-size:28px;line-height:1.25;}"
        "ul{margin:0 0 22px;padding-left:22px;line-height:1.7;font-size:16px;}"
        f".notes{{border-top:1px dashed {border};padding-top:14px;font-size:13px;opacity:.82;}}"
        ".controls{display:flex;gap:8px;align-items:center;}"
        f"button{{background:{accent};color:#08101c;border:none;border-radius:8px;padding:6px 12px;font-weight:600;cursor:pointer;}}"
        "</style></head><body>"
        f"<header><strong>{html.escape(title)}</strong>"
        '<div class="controls">'
        '<button type="button" onclick="step(-1)">← Назад</button>'
        '<span id="counter">1 / ' + str(total) + "</span>"
        '<button type="button" onclick="step(1)">Вперёд →</button>'
        "</div></header>"
        f"<main>{''.join(sections_html)}</main>"
        "<script>"
        "let cur=0;const slides=[...document.querySelectorAll('.slide')];"
        "function show(i){if(!slides.length)return;cur=(i+slides.length)%slides.length;"
        "slides.forEach((s,idx)=>s.classList.toggle('active',idx===cur));"
        "document.getElementById('counter').textContent=`${cur+1} / ${slides.length}`;}"
        "function step(d){show(cur+d);}"
        "document.addEventListener('keydown',e=>{if(e.key==='ArrowRight')step(1);if(e.key==='ArrowLeft')step(-1);});"
        "</script></body></html>"
    )


def render_storyboard_svg(
    *,
    concept: str,
    style: str,
    aspect_ratio: str,
    scenes: list[dict[str, Any]],
) -> str:
    """Render an offline multi-panel SVG storyboard preview card."""
    cols = 2
    rows = max(1, (len(scenes) + 1) // 2)
    cell_w, cell_h = 360, 210
    width = cols * cell_w + 40
    height = 70 + rows * cell_h + 20

    panels: list[str] = []
    for idx, scene in enumerate(scenes):
        r, c = divmod(idx, cols)
        x = 20 + c * cell_w
        y = 70 + r * cell_h
        s_title = html.escape(str(scene.get("title") or f"Scene {idx + 1}"))[:38]
        shot = html.escape(str(scene.get("shot") or "Wide Shot"))[:32]
        prompt = html.escape(str(scene.get("visual_prompt") or ""))[:52]
        panels.append(
            f'<g transform="translate({x},{y})">'
            f'<rect x="6" y="6" width="{cell_w - 12}" height="{cell_h - 14}" rx="12" fill="#131c31" stroke="#334155" stroke-width="1.5"/>'
            f'<rect x="18" y="18" width="{cell_w - 36}" height="106" rx="8" fill="#0f172a" stroke="#38bdf8" stroke-opacity="0.4"/>'
            f'<text x="28" y="44" fill="#38bdf8" font-size="12" font-family="monospace">SCENE {idx + 1} · {shot}</text>'
            f'<text x="28" y="76" fill="#e2e8f0" font-size="14" font-weight="bold" font-family="sans-serif">{s_title}</text>'
            f'<text x="28" y="102" fill="#94a3b8" font-size="11" font-family="monospace">{aspect_ratio} · {html.escape(style)}</text>'
            f'<text x="18" y="150" fill="#cbd5e1" font-size="11" font-family="sans-serif">{prompt}</text>'
            "</g>"
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="#0b1120"/>'
        f'<text x="24" y="34" fill="#f8fafc" font-size="18" font-weight="bold" font-family="sans-serif">Storyboard: {html.escape(concept[:54])}</text>'
        f'<text x="24" y="54" fill="#94a3b8" font-size="12" font-family="monospace">Style={html.escape(style)} | Ratio={html.escape(aspect_ratio)} | Scenes={len(scenes)}</text>'
        f"{''.join(panels)}</svg>"
    )


def evaluate_anti_cliche(text: str) -> tuple[float, list[str]]:
    """Score draft text quality against common AI clichés (0.0..1.0)."""
    low = text.lower()
    hits = [pat for pat in _CLICHE_PATTERNS if pat in low]
    score = max(0.35, round(1.0 - 0.18 * len(hits), 3))
    return score, hits


@dataclass(slots=True)
class AdapterProbeStatus:
    engine: str
    online: bool
    detail: str


class PipelineAdapterHub:
    """Probes real local/cloud engines and provides deterministic MockPipelineRunner fallbacks."""

    def __init__(
        self,
        *,
        vault: SecretVault,
        artifacts_dir: Path,
        obsidian_search: ObsidianSearchService | None = None,
        providers_snapshot: list[ProviderStatus] | None = None,
    ) -> None:
        self._vault = vault
        self._artifacts_dir = artifacts_dir
        self._obsidian_search = obsidian_search
        self._providers_snapshot = providers_snapshot or []

    def update_providers_snapshot(self, providers: list[ProviderStatus]) -> None:
        self._providers_snapshot = providers

    def probe_local_cli_binary(self, binary_name: str) -> AdapterProbeStatus:
        found = shutil.which(binary_name)
        if found:
            return AdapterProbeStatus(engine=binary_name, online=True, detail=found)
        return AdapterProbeStatus(engine=binary_name, online=False, detail="binary not installed")

    def resolve_safe_audio_input(
        self,
        *,
        audio_path: str | None,
        project_root: Path | None = None,
        protected_paths: list[str] | None = None,
    ) -> Path | None:
        if not audio_path or not audio_path.strip():
            return None
        candidate_roots = [self._artifacts_dir]
        if project_root is not None and project_root.is_dir():
            candidate_roots.append(project_root)

        last_err: Exception | None = None
        for root in candidate_roots:
            resolver = SafePathResolver(base_dir=root, protected_paths=protected_paths or ())
            try:
                return resolver.resolve(audio_path, must_exist=True)
            except PathSecurityError as exc:
                raise exc
            except FileNotFoundError as exc:
                last_err = exc
        if last_err is not None:
            raise FileNotFoundError(f"Audio file not found in artifacts or active project: {audio_path}")
        return None

    async def gather_obsidian_context(self, query: str, *, limit: int = 4) -> list[dict[str, Any]]:
        if self._obsidian_search is None or not query.strip():
            return []
        res = await self._obsidian_search.search(query=query, mode="hybrid", limit=limit)
        return [
            {
                "citation": chunk.citation,
                "rel_path": chunk.rel_path,
                "note_title": chunk.note_title,
                "excerpt": chunk.content[:360],
                "rrf_score": chunk.rrf_score,
            }
            for chunk in res.chunks
        ]

    @staticmethod
    def build_slides_structure(
        *,
        topic: str,
        slides_count: int,
        audience: str,
        obsidian_hits: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        slides: list[dict[str, Any]] = [
            {
                "title": topic.strip()[:90],
                "bullets": [
                    f"Аудитория: {audience}",
                    f"Сформировано локальным конвейером OmniAI Hub ({slides_count} слайдов)",
                    "Контрактная совместимость: Marp / Slidev / Gamma Smart-Handoff",
                ],
                "speaker_notes": f"Вводный слайд по теме «{topic}».",
            }
        ]
        templates = [
            ("Архитектурный контекст и предпосылки", [
                "Ключевые ограничения и требования Windows 11 / Local-First",
                "Изоляция данных и предсказуемость исполнения",
                f"Опора на факты: {obsidian_hits[0]['citation']}" if obsidian_hits else "Опора на локальную базу знаний",
            ]),
            ("Ключевое решение и пайплайн", [
                "Четырёхступенчатый поток: Stage -> Transform -> Quality Gate -> Artifact Store",
                "Детерминированный оффлайн-фолбэк без облачных ключей",
                "Хранение метаданных, SHA-256 и закрепление артефактов",
            ]),
            ("Безопасность и верификация", [
                "SafePathResolver против Win32 Path Traversal и ADS",
                "SecretRedactor и неизменяемый журнал audit_logs",
                "Автоматическая проверка качества на выходе каждой стадии",
            ]),
            ("Дорожная карта и следующие шаги", [
                "Внедрение в рабочие сценарии команды",
                "Подключение локальных/облачных рендереров по мере готовности",
                "Контроль стоимости и латентности в локальном LLMOps",
            ]),
        ]
        for idx in range(1, slides_count):
            tmpl_title, tmpl_bullets = templates[(idx - 1) % len(templates)]
            suffix = f" (часть {idx})" if idx > len(templates) else ""
            slides.append(
                {
                    "title": f"{tmpl_title}{suffix}",
                    "bullets": tmpl_bullets,
                    "speaker_notes": f"Раскройте тезисы раздела «{tmpl_title}» для аудитории ({audience}).",
                }
            )
        return slides[:slides_count]

    @staticmethod
    def slides_to_marp_markdown(
        *,
        topic: str,
        theme: str,
        slides: list[dict[str, Any]],
    ) -> str:
        chunks = [
            "---\n"
            "marp: true\n"
            f"theme: {theme}\n"
            "paginate: true\n"
            "---\n"
        ]
        for idx, s in enumerate(slides):
            if idx > 0:
                chunks.append("\n---\n\n")
            chunks.append(f"# {s['title']}\n\n")
            for b in s.get("bullets") or []:
                chunks.append(f"- {b}\n")
            notes = str(s.get("speaker_notes") or "").strip()
            if notes:
                chunks.append(f"\n<!-- {notes} -->\n")
        return "".join(chunks)

    @staticmethod
    def build_storyboard_scenes(
        *,
        concept: str,
        scenes_count: int,
        visual_style: str,
        aspect_ratio: str,
    ) -> list[dict[str, Any]]:
        shots = ["Establishing Wide", "Medium Tracking", "Close-Up Detail", "Aerial Pullback"]
        scenes: list[dict[str, Any]] = []
        for idx in range(scenes_count):
            shot = shots[idx % len(shots)]
            scenes.append(
                {
                    "scene_number": idx + 1,
                    "title": f"Сцена {idx + 1}: {concept[:36]}",
                    "shot": shot,
                    "duration_sec": 4,
                    "visual_prompt": f"{visual_style}, {shot.lower()}, {concept[:60]}, ar {aspect_ratio}",
                    "audio_cue": "Атмосферный саунд-дизайн и мягкий переход",
                }
            )
        return scenes

    @staticmethod
    def build_suno_prompt_bundle(
        *,
        mood_idea: str,
        genre: str,
        bpm: int,
        instrumental: bool,
    ) -> dict[str, Any]:
        style_prompt = (
            f"{genre}, {bpm} bpm, atmospheric production, crisp stereo mix, "
            f"{'instrumental only' if instrumental else 'expressive vocals'}"
        )[:200]
        lyrics = (
            "[Instrumental Track — No Vocals]"
            if instrumental
            else (
                f"[Intro]\n(Ambient pulse, {bpm} BPM)\n\n"
                f"[Verse 1]\n{mood_idea.strip()}\nСквозь локальный контур льётся чистый свет.\n\n"
                f"[Chorus]\nПульс идей звучит в тишине ночных огней,\nКаждый шаг точнее, ритм звучит сильней.\n\n"
                "[Outro]\n(Fade out with warm analog delay)"
            )
        )
        return {
            "title": f"{genre.title()} — {mood_idea.strip()[:42]}",
            "style_prompt": style_prompt,
            "lyrics": lyrics,
            "instrumental": instrumental,
        }


__all__ = [
    "AdapterProbeStatus",
    "PipelineAdapterHub",
    "evaluate_anti_cliche",
    "generate_valid_pdf_bytes",
    "generate_valid_wav_bytes",
    "normalize_tts_text",
    "render_slides_html",
    "render_storyboard_svg",
    "split_semantic_chunks",
    "verify_audio_integrity",
    "verify_pdf_page_count",
]
