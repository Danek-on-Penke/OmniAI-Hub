import { useQuery } from "@tanstack/react-query";
import {
  Box,
  Check,
  Copy,
  Download,
  FileText,
  Film,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  RefreshCw,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { HubApiClient } from "../../api/client";
import type { Artifact, ArtifactType } from "../../types/api";

export type MediaStudioKind = "image" | "video" | "3d_model";

export interface MediaWorkbenchPanelProps {
  isOpen?: boolean;
  apiClient: HubApiClient | null;
  selectedMediaType: MediaStudioKind;
  aspectRatio: string;
  styleLabel: string;
}

type MediaFilter = "all" | "image" | "video" | "3d_model";

const MEDIA_ARTIFACT_TYPES = new Set<ArtifactType>([
  "image",
  "video",
  "3d_model",
  "html",
  "pdf",
]);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} МБ`;
}

function extractPromptFromMetadata(artifact: Artifact): string {
  const prompt = artifact.metadata?.prompt;
  if (typeof prompt === "string" && prompt.trim()) return prompt.trim();
  const desc = artifact.metadata?.description;
  if (typeof desc === "string" && desc.trim()) return desc.trim();
  return artifact.filename;
}

function getAspectBoxStyle(aspectRatio: string): { aspectRatio: string } {
  if (aspectRatio === "16:9") return { aspectRatio: "16 / 9" };
  if (aspectRatio === "1:1") return { aspectRatio: "1 / 1" };
  if (aspectRatio === "9:16") return { aspectRatio: "9 / 16" };
  if (aspectRatio === "4:3") return { aspectRatio: "4 / 3" };
  return { aspectRatio: "16 / 10" };
}

function MediaThumbnailTile({
  apiClient,
  artifact,
  selected,
  onSelect,
}: {
  apiClient: HubApiClient;
  artifact: Artifact;
  selected: boolean;
  onSelect: () => void;
}) {
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);

  useEffect(() => {
    if (artifact.artifact_type !== "image") {
      setThumbUrl(null);
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;
    void apiClient
      .fetchArtifactBlob(artifact.id, true)
      .then(({ blob }) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setThumbUrl(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setThumbUrl(null);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [apiClient, artifact.artifact_type, artifact.id]);

  return (
    <button
      type="button"
      onClick={onSelect}
      title={artifact.filename}
      className={`tactile-btn group relative flex flex-col overflow-hidden rounded-xl border p-1.5 text-left transition ${
        selected
          ? "border-[#B56840] bg-[rgba(181,104,64,0.16)] shadow-sm"
          : "border-[#C6B6A6]/45 bg-white/55 hover:bg-white/80"
      }`}
    >
      <div className="flex h-16 w-full items-center justify-center overflow-hidden rounded-lg bg-[#EAE2D8]/70">
        {thumbUrl ? (
          <img
            src={thumbUrl}
            alt={artifact.filename}
            className="h-full w-full object-cover"
          />
        ) : artifact.artifact_type === "video" ? (
          <Film className="h-5 w-5 text-[#8C4A28]" />
        ) : artifact.artifact_type === "3d_model" ? (
          <Box className="h-5 w-5 text-[#8C4A28]" />
        ) : artifact.artifact_type === "image" ? (
          <ImageIcon className="h-5 w-5 text-[#8C4A28]" />
        ) : (
          <FileText className="h-5 w-5 text-[#8C4A28]" />
        )}
      </div>
      <div className="mt-1 truncate text-[10px] font-medium text-hub-text">
        {artifact.filename}
      </div>
    </button>
  );
}

export function MediaWorkbenchPanel({
  isOpen = true,
  apiClient,
  selectedMediaType,
  aspectRatio,
  styleLabel,
}: MediaWorkbenchPanelProps) {
  const [filter, setFilter] = useState<MediaFilter>("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  const artifactsQuery = useQuery({
    queryKey: ["artifacts", "workbench", 80],
    queryFn: () => apiClient!.listArtifacts({ limit: 80 }),
    enabled: Boolean(isOpen && apiClient),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const mediaArtifacts = useMemo(() => {
    const items = artifactsQuery.data ?? [];
    const visual = items.filter((a) => MEDIA_ARTIFACT_TYPES.has(a.artifact_type));
    if (filter === "all") return visual;
    return visual.filter((a) => a.artifact_type === filter);
  }, [artifactsQuery.data, filter]);

  const selectedArtifact = useMemo(() => {
    if (mediaArtifacts.length === 0) return null;
    if (selectedId) {
      const found = mediaArtifacts.find((a) => a.id === selectedId);
      if (found) return found;
    }
    return (
      mediaArtifacts.find((a) => a.artifact_type === selectedMediaType) ??
      mediaArtifacts[0]
    );
  }, [mediaArtifacts, selectedId, selectedMediaType]);

  useEffect(() => {
    if (!isOpen || !apiClient || !selectedArtifact) {
      setPreviewUrl(null);
      setPreviewError(null);
      setPreviewLoading(false);
      return;
    }
    const shouldPreview =
      selectedArtifact.artifact_type === "image" ||
      selectedArtifact.artifact_type === "video" ||
      selectedArtifact.artifact_type === "html";
    if (!shouldPreview) {
      setPreviewUrl(null);
      setPreviewError(null);
      setPreviewLoading(false);
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    setPreviewLoading(true);
    setPreviewError(null);

    void apiClient
      .fetchArtifactBlob(selectedArtifact.id, true)
      .then(({ blob }) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setPreviewUrl(objectUrl);
      })
      .catch((err) => {
        if (cancelled) return;
        setPreviewUrl(null);
        setPreviewError(
          err instanceof Error ? err.message : "Не удалось загрузить предпросмотр",
        );
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [apiClient, isOpen, selectedArtifact]);

  const handleDownload = async () => {
    if (!apiClient || !selectedArtifact) return;
    try {
      const { blob, filename } = await apiClient.fetchArtifactBlob(
        selectedArtifact.id,
        false,
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || selectedArtifact.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch {
      // Ignore transient download error
    }
  };

  const handleCopyPrompt = async () => {
    if (!selectedArtifact) return;
    try {
      await navigator.clipboard.writeText(
        extractPromptFromMetadata(selectedArtifact),
      );
      setCopiedPrompt(true);
      window.setTimeout(() => setCopiedPrompt(false), 1400);
    } catch {
      // Ignore clipboard failure
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Header Controls */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#604430]/20 px-3.5 py-2.5">
        <div
          role="tablist"
          aria-label="Фильтр медиа"
          className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
        >
          {(
            [
              { id: "all", label: "Все" },
              { id: "image", label: "Фото" },
              { id: "video", label: "Видео" },
              { id: "3d_model", label: "3D" },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={filter === item.id}
              onClick={() => setFilter(item.id)}
              className={`tactile-btn rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                filter === item.id
                  ? "glass-segmented-tab-active text-[#1c1917]"
                  : "text-hub-textSecondary hover:text-hub-text"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => void artifactsQuery.refetch()}
          disabled={artifactsQuery.isFetching || !apiClient}
          title="Обновить галерею артефактов"
          className="tactile-btn inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#C6B6A6]/45 bg-white/60 text-hub-textSecondary hover:bg-white/85"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${
              artifactsQuery.isFetching ? "animate-spin" : ""
            }`}
          />
        </button>
      </div>

      {/* Main Canvas + Gallery */}
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3.5">
        {/* Main Canvas Card */}
        <div className="glass-inner-card flex flex-col gap-3 rounded-2xl p-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2.5 py-0.5 font-medium text-[#8C4A28]">
                {selectedMediaType === "video"
                  ? "Видео"
                  : selectedMediaType === "3d_model"
                    ? "3D-сцена"
                    : "Изображение"}
              </span>
              {aspectRatio !== "default" && (
                <span className="glass-chip rounded-full px-2 py-0.5 text-[10px]">
                  {aspectRatio}
                </span>
              )}
              {styleLabel !== "default" && (
                <span className="glass-chip rounded-full px-2 py-0.5 text-[10px]">
                  {styleLabel}
                </span>
              )}
            </div>
            {selectedArtifact && (
              <span className="tabular-nums text-[10px] text-hub-textMuted">
                {formatBytes(selectedArtifact.size_bytes)}
              </span>
            )}
          </div>

          {!selectedArtifact ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#C6B6A6]/60 bg-white/35 px-4 py-8 text-center">
              <div
                style={getAspectBoxStyle(aspectRatio)}
                className="flex max-h-36 w-full max-w-[220px] flex-col items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.08)] p-3"
              >
                <ImageIcon className="h-6 w-6 text-[#8C4A28]" />
                <span className="mt-1.5 text-[11px] font-medium text-[#8C4A28]">
                  Холст ({aspectRatio === "default" ? "Авто" : aspectRatio})
                </span>
              </div>
              <p className="mt-3 max-w-xs text-xs text-hub-textSecondary">
                Опишите сцену в чате слева или запустите генерацию в
                Пайплайнах — изображения, видео и 3D-ассеты появятся на холсте.
              </p>
            </div>
          ) : (
            <>
              <div className="relative flex min-h-[200px] items-center justify-center overflow-hidden rounded-xl border border-[#C6B6A6]/35 bg-[#EFE8DF]/75 p-2">
                {previewLoading ? (
                  <div className="flex items-center gap-2 py-12 text-xs text-hub-textMuted">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>Загрузка предпросмотра...</span>
                  </div>
                ) : previewError ? (
                  <div className="p-4 text-center text-xs text-hub-err">
                    {previewError}
                  </div>
                ) : selectedArtifact.artifact_type === "image" && previewUrl ? (
                  <img
                    src={previewUrl}
                    alt={selectedArtifact.filename}
                    onClick={() => setLightboxOpen(true)}
                    className="max-h-[300px] w-full cursor-zoom-in rounded-lg object-contain"
                  />
                ) : selectedArtifact.artifact_type === "video" && previewUrl ? (
                  <video
                    controls
                    playsInline
                    src={previewUrl}
                    className="max-h-[300px] w-full rounded-lg bg-black/85"
                  />
                ) : selectedArtifact.artifact_type === "html" && previewUrl ? (
                  <iframe
                    title={selectedArtifact.filename}
                    sandbox=""
                    src={previewUrl}
                    className="h-[260px] w-full rounded-lg border-0 bg-white"
                  />
                ) : (
                  <div className="flex flex-col items-center justify-center py-8 text-center">
                    <Box className="h-8 w-8 text-[#8C4A28]" />
                    <div className="mt-2 text-xs font-semibold text-hub-text">
                      {selectedArtifact.filename}
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-hub-textMuted">
                      {selectedArtifact.mime_type}
                    </div>
                  </div>
                )}
              </div>

              <div className="space-y-1">
                <div className="truncate text-xs font-semibold text-hub-text">
                  {selectedArtifact.filename}
                </div>
                <div className="line-clamp-2 text-[11px] text-hub-textSecondary">
                  {extractPromptFromMetadata(selectedArtifact)}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleDownload()}
                  className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>Скачать</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopyPrompt()}
                  className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-[#C6B6A6]/50 bg-white/70 px-3 py-1.5 text-xs font-medium text-hub-textSecondary hover:bg-white hover:text-hub-text"
                >
                  {copiedPrompt ? (
                    <Check className="h-3.5 w-3.5 text-emerald-700" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  <span>{copiedPrompt ? "Скопировано" : "Копировать промпт"}</span>
                </button>
                {(selectedArtifact.artifact_type === "image" ||
                  selectedArtifact.artifact_type === "html") &&
                  previewUrl && (
                    <button
                      type="button"
                      onClick={() => setLightboxOpen(true)}
                      className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-[#C6B6A6]/50 bg-white/70 px-3 py-1.5 text-xs font-medium text-hub-textSecondary hover:bg-white hover:text-hub-text"
                    >
                      <Maximize2 className="h-3.5 w-3.5" />
                      <span>Во весь экран</span>
                    </button>
                  )}
              </div>
            </>
          )}
        </div>

        {/* Thumbnails Gallery */}
        {mediaArtifacts.length > 0 && apiClient && (
          <div>
            <div className="mb-2 flex items-center justify-between text-[11px] font-medium text-hub-textSecondary">
              <span>Галерея версий ({mediaArtifacts.length})</span>
            </div>
            <div className="grid grid-cols-3 gap-2">
              {mediaArtifacts.slice(0, 12).map((artifact) => (
                <MediaThumbnailTile
                  key={artifact.id}
                  apiClient={apiClient}
                  artifact={artifact}
                  selected={selectedArtifact?.id === artifact.id}
                  onSelect={() => setSelectedId(artifact.id)}
                />
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Fullscreen Modal Preview */}
      {lightboxOpen && previewUrl && selectedArtifact && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Просмотр ${selectedArtifact.filename}`}
          onClick={() => setLightboxOpen(false)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-6 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="glass-modal relative flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-[24px] p-4"
          >
            <div className="mb-3 flex items-center justify-between gap-3">
              <div className="truncate text-sm font-semibold text-hub-text">
                {selectedArtifact.filename}
              </div>
              <button
                type="button"
                onClick={() => setLightboxOpen(false)}
                aria-label="Закрыть просмотр"
                className="tactile-btn rounded-full border border-white/70 bg-white/75 p-1.5 text-hub-text hover:bg-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden rounded-2xl bg-black/5 p-2">
              {selectedArtifact.artifact_type === "image" ? (
                <img
                  src={previewUrl}
                  alt={selectedArtifact.filename}
                  className="max-h-[75vh] w-auto rounded-xl object-contain"
                />
              ) : (
                <iframe
                  title={selectedArtifact.filename}
                  sandbox=""
                  src={previewUrl}
                  className="h-[72vh] w-full rounded-xl border-0 bg-white"
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
