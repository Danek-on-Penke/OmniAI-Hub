import { useQuery } from "@tanstack/react-query";
import {
  AudioLines,
  BookPlus,
  Check,
  Download,
  FileAudio,
  Loader2,
  MessageSquarePlus,
  Pause,
  Play,
  RefreshCw,
  Upload,
  X,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type MouseEvent,
} from "react";
import type { HubApiClient } from "../../api/client";
import type {
  Artifact,
  MediaTranscribeEngine,
  MediaTranscribeResponse,
} from "../../types/api";
import { GlassSelect, type GlassSelectOption } from "../GlassSelect";

export interface AudioWorkbenchPanelProps {
  isOpen?: boolean;
  apiClient: HubApiClient | null;
  audioModeLabel: string;
  audioLanguage: string;
  audioTempoOrDuration: string;
  mockEnabled?: boolean;
  onInsertTextToChat?: (text: string) => void;
}

const SPEED_OPTIONS = [0.75, 1, 1.25, 1.5] as const;
const BAR_COUNT = 32;
const TRANSCRIBE_EXTS = new Set([
  ".mp3",
  ".wav",
  ".ogg",
  ".m4a",
  ".mp4",
  ".mkv",
  ".webm",
]);

const TRANSCRIBE_LANG_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "auto", label: "Язык: Авто" },
  { value: "ru", label: "Русский (RU)" },
  { value: "en", label: "English (EN)" },
];

function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const total = Math.floor(seconds);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} МБ`;
}

function computeSeededBarAmplitude(seedKey: string, idx: number): number {
  let hash = 2166136261;
  for (let i = 0; i < seedKey.length; i++) {
    hash ^= seedKey.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const wave =
    Math.sin((idx + 1) * 0.72 + (hash & 255) * 0.1) * 0.35 +
    Math.cos((idx + 3) * 1.15 - ((hash >> 8) & 255) * 0.05) * 0.25;
  return Math.max(0.22, Math.min(0.96, 0.54 + wave));
}

function isAudioArtifact(artifact: Artifact): boolean {
  return (
    artifact.artifact_type === "audio" ||
    artifact.artifact_type === "stems_bundle" ||
    artifact.mime_type.toLowerCase().startsWith("audio/")
  );
}

export function AudioWorkbenchPanel({
  isOpen = true,
  apiClient,
  audioModeLabel,
  audioLanguage,
  audioTempoOrDuration,
  mockEnabled = false,
  onInsertTextToChat,
}: AudioWorkbenchPanelProps) {
  const [subTab, setSubTab] = useState<"player" | "transcribe">("player");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioLoading, setAudioLoading] = useState(false);
  const [audioError, setAudioError] = useState<string | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] =
    useState<(typeof SPEED_OPTIONS)[number]>(1);
  const [animPhase, setAnimPhase] = useState(0);

  // Transcription state
  const [transcribeFile, setTranscribeFile] = useState<File | null>(null);
  const [isDragOverMedia, setIsDragOverMedia] = useState(false);
  const [transcribeEngine, setTranscribeEngine] =
    useState<MediaTranscribeEngine>(mockEnabled ? "mock" : "cloud_free");
  const [transcribeLang, setTranscribeLang] = useState<string>("auto");
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [transcribeError, setTranscribeError] = useState<string | null>(null);
  const [transcriptResult, setTranscriptResult] =
    useState<MediaTranscribeResponse | null>(null);
  const [obsidianSavedPath, setObsidianSavedPath] = useState<string | null>(
    null,
  );
  const [savingObsidian, setSavingObsidian] = useState(false);
  const [insertedToast, setInsertedToast] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);

  const mediaStatusQuery = useQuery({
    queryKey: ["media-status"],
    queryFn: () => apiClient!.getMediaStatus(),
    enabled: Boolean(isOpen && apiClient && subTab === "transcribe"),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const artifactsQuery = useQuery({
    queryKey: ["artifacts", "workbench", 80],
    queryFn: () => apiClient!.listArtifacts({ limit: 80 }),
    enabled: Boolean(isOpen && apiClient),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const audioArtifacts = useMemo(
    () => (artifactsQuery.data ?? []).filter(isAudioArtifact),
    [artifactsQuery.data],
  );

  const selectedArtifact = useMemo(() => {
    if (audioArtifacts.length === 0) return null;
    if (selectedId) {
      const found = audioArtifacts.find((a) => a.id === selectedId);
      if (found) return found;
    }
    return audioArtifacts[0];
  }, [audioArtifacts, selectedId]);

  useEffect(() => {
    if (
      !isOpen ||
      !apiClient ||
      !selectedArtifact ||
      selectedArtifact.artifact_type === "stems_bundle"
    ) {
      setAudioUrl(null);
      setAudioError(null);
      setAudioLoading(false);
      setIsPlaying(false);
      setCurrentTime(0);
      setDuration(0);
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    setAudioLoading(true);
    setAudioError(null);
    setIsPlaying(false);
    setCurrentTime(0);
    setDuration(0);

    void apiClient
      .fetchArtifactBlob(selectedArtifact.id, true)
      .then(({ blob }) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setAudioUrl(objectUrl);
      })
      .catch((err) => {
        if (cancelled) return;
        setAudioUrl(null);
        setAudioError(
          err instanceof Error ? err.message : "Не удалось загрузить аудио",
        );
      })
      .finally(() => {
        if (!cancelled) setAudioLoading(false);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [apiClient, isOpen, selectedArtifact]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = playbackRate;
    }
  }, [audioUrl, playbackRate]);

  useEffect(() => {
    if (!isPlaying) return;
    let rafId = 0;
    const tick = (now: number) => {
      setAnimPhase(now / 140);
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [isPlaying]);

  const barHeights = useMemo(() => {
    const seed = selectedArtifact?.id ?? audioModeLabel;
    return Array.from({ length: BAR_COUNT }, (_, idx) =>
      computeSeededBarAmplitude(seed, idx),
    );
  }, [audioModeLabel, selectedArtifact?.id]);

  const progressRatio = duration > 0 ? Math.min(1, currentTime / duration) : 0;

  const togglePlay = () => {
    const el = audioRef.current;
    if (!el || !audioUrl) return;
    if (el.paused) {
      void el.play().catch(() => {
        setAudioError("Браузер отклонил воспроизведение аудио");
      });
    } else {
      el.pause();
    }
  };

  const handleSeekClick = (e: MouseEvent<HTMLDivElement>) => {
    const el = audioRef.current;
    if (!el || !duration || duration <= 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    el.currentTime = ratio * duration;
    setCurrentTime(el.currentTime);
  };

  const handleDownload = async (artifact: Artifact) => {
    if (!apiClient) return;
    try {
      const { blob, filename } = await apiClient.fetchArtifactBlob(
        artifact.id,
        false,
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || artifact.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch {
      // Ignore silent download error
    }
  };

  const handlePickMediaFile = (file: File | null) => {
    if (!file) return;
    const dot = file.name.lastIndexOf(".");
    const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
    if (!TRANSCRIBE_EXTS.has(ext)) {
      setTranscribeError(
        `Формат ${ext || "(неизвестен)"} не поддерживается. Разрешены: .mp3, .wav, .ogg, .m4a, .mp4, .mkv, .webm`,
      );
      return;
    }
    setTranscribeFile(file);
    setTranscribeError(null);
    setTranscriptResult(null);
    setObsidianSavedPath(null);
  };

  const handleMediaDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOverMedia(false);
    const f = e.dataTransfer.files?.[0] ?? null;
    handlePickMediaFile(f);
  };

  const handleRunTranscribe = async () => {
    if (!apiClient || !transcribeFile) return;
    setIsTranscribing(true);
    setTranscribeError(null);
    setObsidianSavedPath(null);
    try {
      const res = await apiClient.transcribeMedia({
        file: transcribeFile,
        engine: transcribeEngine,
        language: transcribeLang,
      });
      setTranscriptResult(res);
    } catch (err) {
      setTranscribeError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsTranscribing(false);
    }
  };

  const handleSaveTranscriptToObsidian = async () => {
    if (!apiClient || !transcriptResult) return;
    setSavingObsidian(true);
    setTranscribeError(null);
    try {
      const rawBase = (transcribeFile?.name || "media")
        .replace(/\.[^.]+$/, "")
        .replace(/[^\p{L}\p{N}_-]+/gu, "-")
        .slice(0, 48);
      const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
      const relPath = `Transcripts/${rawBase || "media"}-${stamp}.md`;
      const lines = [
        `# Расшифровка: ${transcribeFile?.name || "Аудио/Видео"}`,
        "",
        `- **Движок:** \`${transcriptResult.engine_used}\``,
        `- **Длительность:** ${formatDuration(transcriptResult.duration_sec)}`,
        "",
        "## Полный текст",
        "",
        transcriptResult.text,
      ];
      if (transcriptResult.segments.length > 0) {
        lines.push("", "## Таймкоды", "");
        for (const seg of transcriptResult.segments) {
          lines.push(
            `- \`[${formatDuration(seg.start)} → ${formatDuration(seg.end)}]\` ${seg.text}`,
          );
        }
      }
      const saved = await apiClient.saveObsidianNote(relPath, lines.join("\n"));
      setObsidianSavedPath(saved.rel_path);
    } catch (err) {
      setTranscribeError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingObsidian(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Header + Sub-tabs */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#604430]/20 px-3.5 py-2.5">
        <div
          role="tablist"
          aria-label="Разделы аудио-студии"
          className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={subTab === "player"}
            onClick={() => setSubTab("player")}
            className={`tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
              subTab === "player"
                ? "glass-segmented-tab-active text-[#1c1917]"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            Плеер и треки
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subTab === "transcribe"}
            onClick={() => setSubTab("transcribe")}
            className={`tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
              subTab === "transcribe"
                ? "glass-segmented-tab-active text-[#1c1917]"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            Транскрибация Аудио / Видео
          </button>
        </div>

        <div className="flex items-center gap-1.5 text-[11px]">
          <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2 py-0.5 text-[10px] font-medium text-[#8C4A28]">
            {audioModeLabel}
          </span>
          <span className="glass-chip rounded-full px-2 py-0.5 text-[10px]">
            {audioLanguage}
          </span>
          <span className="glass-chip hidden rounded-full px-2 py-0.5 text-[10px] sm:inline">
            {audioTempoOrDuration}
          </span>
          {subTab === "player" && (
            <button
              type="button"
              onClick={() => void artifactsQuery.refetch()}
              disabled={artifactsQuery.isFetching || !apiClient}
              title="Обновить список аудиодублей"
              className="tactile-btn inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-[#C6B6A6]/45 bg-white/60 text-hub-textSecondary hover:bg-white/85"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${
                  artifactsQuery.isFetching ? "animate-spin" : ""
                }`}
              />
            </button>
          )}
        </div>
      </div>

      {subTab === "transcribe" ? (
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3.5">
          {/* Drag-and-drop Media Dropzone */}
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragOverMedia(true);
            }}
            onDragLeave={() => setIsDragOverMedia(false)}
            onDrop={handleMediaDrop}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={`glass-inner-card flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed p-4 text-center transition ${
              isDragOverMedia
                ? "border-[#9E522A] bg-[rgba(196,118,78,0.12)]"
                : "border-[#B8A898]/55 hover:border-[#9E522A]/65"
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp3,.wav,.ogg,.m4a,.mp4,.mkv,.webm"
              className="hidden"
              onChange={(e) => {
                const picked = e.target.files?.[0] ?? null;
                handlePickMediaFile(picked);
                e.target.value = "";
              }}
            />
            {transcribeFile ? (
              <div className="flex w-full items-center justify-between gap-2 text-left">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[rgba(181,104,64,0.16)] text-[#8C4A28]">
                    <FileAudio className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-hub-text">
                      {transcribeFile.name}
                    </div>
                    <div className="tabular-nums text-[11px] text-hub-textMuted">
                      {formatBytes(transcribeFile.size)}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setTranscribeFile(null);
                    setTranscriptResult(null);
                    setTranscribeError(null);
                  }}
                  aria-label="Убрать выбранный файл"
                  className="tactile-btn inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#B8A898]/40 bg-white/70 text-hub-textSecondary hover:text-hub-text"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <>
                <Upload className="h-5 w-5 text-[#8C4A28]" />
                <div className="text-xs font-medium text-hub-text">
                  Перетащите аудио или видеофайл сюда, либо нажмите для выбора
                </div>
                <div className="text-[11px] text-hub-textMuted">
                  Поддерживаются .mp3, .wav, .ogg, .m4a, .mp4, .mkv, .webm
                </div>
              </>
            )}
          </div>

          {/* Engine & Language Controls */}
          <div className="glass-inner-card space-y-2.5 rounded-2xl p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setTranscribeEngine("cloud_free")}
                  className={`tactile-card rounded-xl px-2.5 py-1.5 text-[11px] font-medium transition ${
                    transcribeEngine === "cloud_free"
                      ? "border-[#B56840]/65 bg-[rgba(255,250,244,0.9)] text-[#7C3B1A] ring-2 ring-[#B56840]/20"
                      : "border-[#B8A898]/45 bg-white/55 text-hub-textSecondary hover:bg-white/80"
                  }`}
                >
                  Облачный Whisper / Gemini
                </button>
                <button
                  type="button"
                  onClick={() => setTranscribeEngine("local_cpu")}
                  className={`tactile-card rounded-xl px-2.5 py-1.5 text-[11px] font-medium transition ${
                    transcribeEngine === "local_cpu"
                      ? "border-[#B56840]/65 bg-[rgba(255,250,244,0.9)] text-[#7C3B1A] ring-2 ring-[#B56840]/20"
                      : "border-[#B8A898]/45 bg-white/55 text-hub-textSecondary hover:bg-white/80"
                  }`}
                >
                  Офлайн CPU
                </button>
                {(mockEnabled || mediaStatusQuery.data?.mock_enabled) && (
                  <button
                    type="button"
                    onClick={() => setTranscribeEngine("mock")}
                    className={`tactile-card rounded-xl px-2.5 py-1.5 text-[11px] font-medium transition ${
                      transcribeEngine === "mock"
                        ? "border-[#B56840]/65 bg-[rgba(255,250,244,0.9)] text-[#7C3B1A] ring-2 ring-[#B56840]/20"
                        : "border-[#B8A898]/45 bg-white/55 text-hub-textSecondary hover:bg-white/80"
                    }`}
                  >
                    Mock (Dev)
                  </button>
                )}
              </div>

              <GlassSelect
                ariaLabel="Язык речи"
                size="xs"
                value={transcribeLang}
                onChange={setTranscribeLang}
                options={TRANSCRIBE_LANG_OPTIONS}
              />
            </div>

            {mediaStatusQuery.data && (
              <div className="flex flex-wrap items-center gap-2 text-[10px] text-hub-textMuted">
                <span
                  className={`rounded-full px-2 py-0.5 ${
                    mediaStatusQuery.data.ffmpeg_available
                      ? "bg-hub-okBg text-hub-ok"
                      : "bg-hub-warnBg text-hub-warn"
                  }`}
                >
                  ffmpeg:{" "}
                  {mediaStatusQuery.data.ffmpeg_available
                    ? "готов"
                    : "не найден в PATH"}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 ${
                    mediaStatusQuery.data.faster_whisper_available
                      ? "bg-hub-okBg text-hub-ok"
                      : "bg-[#EAE3DA]/75 text-hub-textMuted"
                  }`}
                >
                  faster-whisper:{" "}
                  {mediaStatusQuery.data.faster_whisper_available
                    ? "установлен"
                    : "не установлен"}
                </span>
                <span>
                  Ключи:{" "}
                  {mediaStatusQuery.data.groq_key_configured ||
                  mediaStatusQuery.data.gemini_key_configured
                    ? [
                        mediaStatusQuery.data.groq_key_configured
                          ? "Groq"
                          : null,
                        mediaStatusQuery.data.gemini_key_configured
                          ? "Gemini"
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" + ")
                    : "не добавлены"}
                </span>
              </div>
            )}

            <div className="flex items-center justify-end">
              <button
                type="button"
                disabled={!apiClient || !transcribeFile || isTranscribing}
                onClick={() => void handleRunTranscribe()}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-medium disabled:opacity-45"
              >
                {isTranscribing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <AudioLines className="h-3.5 w-3.5" />
                )}
                <span>
                  {isTranscribing ? "Расшифровка..." : "Расшифровать"}
                </span>
              </button>
            </div>
          </div>

          {transcribeError && (
            <div className="rounded-xl border border-hub-err/25 bg-hub-errBg/90 px-3 py-2 text-xs text-hub-err">
              {transcribeError}
            </div>
          )}

          {transcriptResult && (
            <div className="glass-inner-card flex min-h-0 flex-1 flex-col gap-2.5 rounded-2xl p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#604430]/15 pb-2">
                <div className="text-[11px] text-hub-textSecondary">
                  Движок:{" "}
                  <span className="font-mono font-medium text-hub-text">
                    {transcriptResult.engine_used}
                  </span>{" "}
                  ·{" "}
                  <span className="tabular-nums">
                    {formatDuration(transcriptResult.duration_sec)}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {onInsertTextToChat && (
                    <button
                      type="button"
                      onClick={() => {
                        onInsertTextToChat(transcriptResult.text);
                        setInsertedToast(true);
                        window.setTimeout(() => setInsertedToast(false), 1800);
                      }}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1 text-[11px] font-medium"
                    >
                      {insertedToast ? (
                        <Check className="h-3 w-3" />
                      ) : (
                        <MessageSquarePlus className="h-3 w-3" />
                      )}
                      <span>
                        {insertedToast ? "Вставлено" : "Вставить в чат"}
                      </span>
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={!apiClient || savingObsidian}
                    onClick={() => void handleSaveTranscriptToObsidian()}
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text disabled:opacity-45"
                  >
                    {savingObsidian ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <BookPlus className="h-3 w-3 text-[#8C4A28]" />
                    )}
                    <span>Сохранить в Obsidian</span>
                  </button>
                </div>
              </div>

              {obsidianSavedPath && (
                <div className="rounded-lg bg-hub-okBg px-2.5 py-1 text-[11px] text-hub-ok">
                  Сохранено в Obsidian: <span className="font-mono">{obsidianSavedPath}</span>
                </div>
              )}

              <div className="whitespace-pre-wrap rounded-xl border border-[#C6B6A6]/35 bg-white/55 p-2.5 text-xs leading-relaxed text-hub-text">
                {transcriptResult.text}
              </div>

              {transcriptResult.segments.length > 0 && (
                <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pr-1">
                  {transcriptResult.segments.map((seg, i) => (
                    <div
                      key={`${seg.start}-${i}`}
                      className="flex items-start gap-2 rounded-lg px-2 py-1 text-[11px] hover:bg-white/45"
                    >
                      <span className="tabular-nums shrink-0 rounded bg-[rgba(181,104,64,0.14)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#7C3B1A]">
                        {formatDuration(seg.start)} → {formatDuration(seg.end)}
                      </span>
                      <span className="text-hub-textSecondary">{seg.text}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        /* Player & Takes */
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3.5">
        <audio
          ref={audioRef}
          src={audioUrl ?? undefined}
          onLoadedMetadata={(e) => {
            setDuration(e.currentTarget.duration || 0);
            e.currentTarget.playbackRate = playbackRate;
          }}
          onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onEnded={() => setIsPlaying(false)}
        />

        {/* Glass Audio Player Card */}
        <div className="glass-inner-card flex flex-col gap-3 rounded-2xl p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="truncate text-xs font-semibold text-hub-text">
                {selectedArtifact
                  ? selectedArtifact.filename
                  : "Аудиодорожка ещё не создана"}
              </div>
              <div className="tabular-nums text-[10px] text-hub-textMuted">
                {selectedArtifact
                  ? `${selectedArtifact.mime_type} · ${formatBytes(selectedArtifact.size_bytes)}`
                  : "Настройте режим и темп снизу и отправьте текст или описание трека"}
              </div>
            </div>
            <AudioLines className="h-4 w-4 shrink-0 text-[#8C4A28]" />
          </div>

          {/* Interactive Animated Waveform */}
          <div
            role="slider"
            aria-label="Позиция воспроизведения аудио"
            aria-valuemin={0}
            aria-valuemax={Math.round(duration)}
            aria-valuenow={Math.round(currentTime)}
            tabIndex={audioUrl ? 0 : -1}
            onClick={handleSeekClick}
            className={`flex h-16 items-end gap-[3px] rounded-xl border border-[#C6B6A6]/35 bg-white/50 px-2.5 py-2 ${
              audioUrl ? "cursor-pointer" : "opacity-65"
            }`}
          >
            {barHeights.map((baseAmp, idx) => {
              const barRatio = (idx + 0.5) / BAR_COUNT;
              const isPassed = barRatio <= progressRatio;
              const liveBoost = isPlaying
                ? Math.sin(animPhase + idx * 0.55) * 0.14
                : 0;
              const heightPct = Math.round(
                Math.max(16, Math.min(96, (baseAmp + liveBoost) * 100)),
              );
              return (
                <div
                  key={idx}
                  style={{ height: `${heightPct}%` }}
                  className={`flex-1 rounded-full transition-[height,background-color] duration-150 ${
                    isPassed
                      ? "bg-gradient-to-t from-[#8C4A28] to-[#C87D55]"
                      : isPlaying
                        ? "bg-[#B56840]/45"
                        : "bg-[#B5A495]/55"
                  }`}
                />
              );
            })}
          </div>

          {audioError && (
            <div className="text-[11px] text-hub-err">{audioError}</div>
          )}

          {/* Controls */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={togglePlay}
                disabled={!audioUrl || audioLoading}
                aria-label={isPlaying ? "Пауза" : "Воспроизвести"}
                className="btn-amber-glass tactile-btn inline-flex h-8 w-8 items-center justify-center rounded-full disabled:opacity-45"
              >
                {audioLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : isPlaying ? (
                  <Pause className="h-3.5 w-3.5" />
                ) : (
                  <Play className="h-3.5 w-3.5 translate-x-[0.5px]" />
                )}
              </button>

              <span className="tabular-nums font-mono text-[11px] font-medium text-hub-text">
                {formatDuration(currentTime)} / {formatDuration(duration)}
              </span>
            </div>

            <div className="flex items-center gap-1.5">
              <div
                role="group"
                aria-label="Скорость воспроизведения"
                className="glass-segmented inline-flex items-center gap-0.5 rounded-lg p-0.5"
              >
                {SPEED_OPTIONS.map((rate) => (
                  <button
                    key={rate}
                    type="button"
                    onClick={() => setPlaybackRate(rate)}
                    className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] font-medium ${
                      playbackRate === rate
                        ? "glass-segmented-tab-active text-[#1c1917]"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    {rate}x
                  </button>
                ))}
              </div>

              {selectedArtifact && (
                <button
                  type="button"
                  onClick={() => void handleDownload(selectedArtifact)}
                  title="Скачать аудио"
                  className="tactile-btn inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[#C6B6A6]/50 bg-white/70 text-hub-textSecondary hover:bg-white hover:text-hub-text"
                >
                  <Download className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Takes / Stems List */}
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="mb-2 text-[11px] font-medium text-hub-textSecondary">
            Дубли и треки ({audioArtifacts.length})
          </div>
          {audioArtifacts.length === 0 ? (
            <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-5 text-center">
              <p className="max-w-xs text-xs text-hub-textSecondary">
                Готовые озвучки, музыкальные треки и sfx-дубли из чата или
                пайплайнов появятся в этом списке для быстрого прослушивания.
              </p>
            </div>
          ) : (
            <div className="glass-inner-card space-y-1 overflow-y-auto rounded-2xl p-1.5">
              {audioArtifacts.map((artifact) => {
                const active = selectedArtifact?.id === artifact.id;
                return (
                  <button
                    key={artifact.id}
                    type="button"
                    onClick={() => setSelectedId(artifact.id)}
                    className={`flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition ${
                      active
                        ? "border border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] text-hub-text"
                        : "text-hub-textSecondary hover:bg-white/60 hover:text-hub-text"
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <AudioLines className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
                      <div className="min-w-0">
                        <div className="truncate font-medium text-hub-text">
                          {artifact.filename}
                        </div>
                        <div className="text-[10px] text-hub-textMuted">
                          {artifact.artifact_type === "stems_bundle"
                            ? "Stems / архив"
                            : "Аудио"}
                        </div>
                      </div>
                    </div>
                    <span className="tabular-nums shrink-0 text-[10px] text-hub-textMuted">
                      {formatBytes(artifact.size_bytes)}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
        </div>
      )}
    </div>
  );
}
