/** Multimodal Pipelines & Artifact Store workspace: schema-driven form, WS stage progress, and sandboxed previews. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  Eye,
  FileCode2,
  FileJson,
  FileText,
  Filter,
  Image as ImageIcon,
  Layers,
  Loader2,
  Pin,
  PinOff,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Square,
  Volume2,
  Wrench,
  XCircle,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { HubApiClient } from "../api/client";
import { useHubStore } from "../store/useHubStore";
import type {
  Artifact,
  ArtifactType,
  HandoffSession,
  PipelineInputPropertySchema,
  PipelineManifest,
  PipelineRun,
  PipelineRunStatus,
  Project,
} from "../types/api";
import { GlassCheckbox } from "./GlassCheckbox";
import { GlassSelect } from "./GlassSelect";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface PipelinesViewProps {
  apiClient: HubApiClient;
  activeProject: Project | null;
}

const CATEGORY_LABELS: Record<number, string> = {
  1: "1 · LLM и рассуждения",
  2: "2 · Deep Research и RAG",
  3: "3 · Тексты и редактура",
  4: "4 · Данные, BI и SQL",
  5: "5 · Кодинг и агенты",
  6: "6 · Прототипирование",
  7: "7 · Ревью, QA и AppSec",
  8: "8 · Автоматизация и воркфлоу",
  9: "9 · Изображения и ноды",
  10: "10 · Фото и апскейл",
  11: "11 · Видео и раскадровка",
  12: "12 · Монтаж и дубляж",
  13: "13 · 3D и текстуры",
  14: "14 · UI/UX и презентации",
  15: "15 · TTS и клонирование голоса",
  16: "16 · Музыка и стемы",
  17: "17 · Транскрибация (ASR)",
  18: "18 · Продуктивность и заметки",
  19: "19 · Маркетинг и SEO",
  20: "20 · Образование и STEM",
  21: "21 · Право и финансы",
  22: "22 · Здоровье и психология",
  23: "23 · Геймдев и ассеты",
  24: "24 · OCR и компьютерное зрение",
  25: "25 · AI-инфраструктура",
};

const ARTIFACT_FILTER_OPTIONS: { value: "all" | ArtifactType; label: string }[] = [
  { value: "all", label: "Все типы" },
  { value: "html", label: "HTML Слайды" },
  { value: "markdown", label: "Markdown" },
  { value: "audio", label: "Аудио (.wav)" },
  { value: "image", label: "Изображения (.svg)" },
  { value: "pdf", label: "PDF" },
  { value: "json", label: "JSON" },
  { value: "video", label: "Видео" },
  { value: "3d_model", label: "3D" },
  { value: "pptx", label: "PPTX" },
  { value: "stems_bundle", label: "Stems" },
];

function buildDefaultInputs(manifest: PipelineManifest | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (!manifest) return out;
  const props = manifest.inputs_schema?.properties ?? {};
  for (const [key, prop] of Object.entries(props)) {
    if (prop.default !== undefined) {
      out[key] = prop.default;
    } else if (prop.type === "boolean") {
      out[key] = false;
    } else if (prop.type === "integer" || prop.type === "number") {
      out[key] = prop.minimum ?? 0;
    } else if (Array.isArray(prop.enum) && prop.enum.length > 0) {
      out[key] = prop.enum[0];
    } else {
      out[key] = "";
    }
  }
  return out;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function runStatusMeta(status: PipelineRunStatus): {
  label: string;
  badgeClass: string;
} {
  switch (status) {
    case "COMPLETED":
      return {
        label: "Завершён",
        badgeClass: "border-emerald-700/25 bg-hub-okBg text-hub-ok",
      };
    case "RUNNING":
      return {
        label: "Выполняется",
        badgeClass: "border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]",
      };
    case "AWAITING_HANDOFF":
      return {
        label: "Ожидает браузер",
        badgeClass: "border-amber-700/30 bg-hub-warnBg text-hub-warn",
      };
    case "QUALITY_GATE_FAILED":
      return {
        label: "Не прошёл проверку",
        badgeClass: "border-rose-700/30 bg-hub-errBg text-hub-err",
      };
    case "FAILED":
      return {
        label: "Ошибка",
        badgeClass: "border-rose-700/30 bg-hub-errBg text-hub-err",
      };
    case "CANCELLED":
      return {
        label: "Отменён",
        badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/75 text-hub-textMuted",
      };
    default:
      return {
        label: "В очереди",
        badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/75 text-hub-textSecondary",
      };
  }
}

function artifactTypeIcon(type: ArtifactType) {
  switch (type) {
    case "html":
      return <FileCode2 className="h-4 w-4 text-[#8C4A28]" />;
    case "markdown":
      return <FileText className="h-4 w-4 text-hub-ok" />;
    case "audio":
    case "stems_bundle":
      return <Volume2 className="h-4 w-4 text-[#8C4A28]" />;
    case "image":
      return <ImageIcon className="h-4 w-4 text-[#B56840]" />;
    case "json":
      return <FileJson className="h-4 w-4 text-[#8C4A28]" />;
    default:
      return <FileText className="h-4 w-4 text-hub-textMuted" />;
  }
}

function ArtifactPreviewBox({
  apiClient,
  artifact,
  onDownload,
}: {
  apiClient: HubApiClient;
  artifact: Artifact;
  onDownload: (artifact: Artifact) => void;
}) {
  const [textContent, setTextContent] = useState<string | null>(null);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let createdUrl: string | null = null;

    void (async () => {
      try {
        const { blob } = await apiClient.fetchArtifactBlob(artifact.id, true);
        if (cancelled) return;

        const isTextPreview =
          artifact.artifact_type === "html" ||
          artifact.artifact_type === "markdown" ||
          artifact.artifact_type === "json";

        if (isTextPreview) {
          const decoded = await blob.text();
          if (cancelled) return;
          setTextContent(decoded);
          setBlobUrl(null);
        } else {
          createdUrl = URL.createObjectURL(blob);
          setBlobUrl(createdUrl);
          setTextContent(null);
        }
        setError(null);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof Error ? err.message : "Не удалось загрузить превью артефакта",
        );
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [apiClient, artifact.id, artifact.artifact_type]);

  if (loading) {
    return (
      <div className="glass-code-surface flex h-64 items-center justify-center rounded-xl text-xs text-hub-textMuted">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#8C4A28]" />
        Загрузка предпросмотра ({artifact.filename})...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-hub-err/30 bg-hub-errBg p-4 text-xs text-hub-err">
        Ошибка загрузки предпросмотра: {error}
      </div>
    );
  }

  if (artifact.artifact_type === "html" && textContent !== null) {
    return (
      <div className="space-y-2">
        <div
          title='iframe sandbox="allow-scripts"'
          className="text-[11px] text-hub-textMuted"
        >
          Изолированный предпросмотр слайдов / HTML:
        </div>
        <iframe
          sandbox="allow-scripts"
          srcDoc={textContent}
          title={artifact.filename || artifact.id}
          className="h-[460px] w-full rounded-xl border border-[#B8A898]/40 bg-white shadow-sm"
        />
      </div>
    );
  }

  if (artifact.artifact_type === "markdown" && textContent !== null) {
    return (
      <div className="glass-code-surface max-h-[460px] overflow-y-auto rounded-xl p-4">
        <MarkdownRenderer content={textContent} />
      </div>
    );
  }

  if (artifact.artifact_type === "json" && textContent !== null) {
    let formatted = textContent;
    try {
      formatted = JSON.stringify(JSON.parse(textContent), null, 2);
    } catch {
      // keep raw text
    }
    return (
      <pre className="glass-code-surface max-h-[460px] overflow-auto rounded-xl p-3.5 font-mono text-[11px] leading-relaxed text-hub-text">
        {formatted}
      </pre>
    );
  }

  if (artifact.artifact_type === "audio" && blobUrl) {
    return (
      <div className="glass-code-surface space-y-3 rounded-xl p-4">
        <div className="flex items-center gap-2 text-xs font-medium text-hub-text">
          <Volume2 className="h-4 w-4 text-[#8C4A28]" />
          <span>{artifact.filename}</span>
          <span className="tabular-nums text-[11px] text-hub-textMuted">
            ({formatBytes(artifact.size_bytes)})
          </span>
        </div>
        <audio controls src={blobUrl} className="w-full" />
      </div>
    );
  }

  if (artifact.artifact_type === "image" && blobUrl) {
    return (
      <div className="glass-code-surface flex max-h-[460px] items-center justify-center overflow-auto rounded-xl p-3">
        <img
          src={blobUrl}
          alt={artifact.filename}
          className="max-h-[430px] max-w-full rounded-lg object-contain"
        />
      </div>
    );
  }

  if (artifact.artifact_type === "pdf" && blobUrl) {
    return (
      <div className="space-y-2">
        <iframe
          src={blobUrl}
          title={artifact.filename || artifact.id}
          className="h-[460px] w-full rounded-xl border border-[#B8A898]/40 bg-white"
        />
      </div>
    );
  }

  if (artifact.artifact_type === "video" && blobUrl) {
    return (
      <video
        controls
        src={blobUrl}
        className="max-h-[460px] w-full rounded-xl border border-[#B8A898]/40 bg-[#1C1510]"
      />
    );
  }

  return (
    <div className="glass-code-surface flex flex-col items-start gap-3 rounded-xl p-4 text-xs text-hub-textSecondary">
      <div>
        Файл <code className="font-mono font-medium text-hub-text">{artifact.filename}</code> (
        {artifact.mime_type}, {formatBytes(artifact.size_bytes)}) готов к
        скачиванию.
      </div>
      <button
        type="button"
        onClick={() => onDownload(artifact)}
        className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs"
      >
        <Download className="h-3.5 w-3.5" />
        <span>Скачать файл</span>
      </button>
    </div>
  );
}

export function PipelinesView({ apiClient, activeProject }: PipelinesViewProps) {
  const queryClient = useQueryClient();
  const {
    activePipelineId,
    setActivePipelineId,
    activePipelineRunId,
    setActivePipelineRunId,
    pipelineStageUpdates,
    pipelineStageHistory,
    handoffStatusUpdates,
  } = useHubStore();

  const [catalogSearch, setCatalogSearch] = useState("");
  const [localOnlyFilter, setLocalOnlyFilter] = useState(false);
  const [draftInputsByPipeline, setDraftInputsByPipeline] = useState<
    Record<string, Record<string, unknown>>
  >({});
  const [attachActiveProject, setAttachActiveProject] = useState(true);
  const [formError, setFormError] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);

  const [artifactTypeFilter, setArtifactTypeFilter] = useState<"all" | ArtifactType>("all");
  const [pinnedOnlyFilter, setPinnedOnlyFilter] = useState(false);
  const [selectedRunArtifactsOnly, setSelectedRunArtifactsOnly] = useState(false);
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);

  const manifestsQuery = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiClient.listPipelines(),
  });

  const runsQuery = useQuery({
    queryKey: ["pipeline-runs"],
    queryFn: () => apiClient.listPipelineRuns({ limit: 50 }),
    refetchInterval: 4000,
  });

  const allArtifactsQuery = useQuery({
    queryKey: ["artifacts"],
    queryFn: () => apiClient.listArtifacts({ limit: 200 }),
  });

  const handoffSessionsQuery = useQuery({
    queryKey: ["handoff-sessions"],
    queryFn: () => apiClient.listHandoffSessions(undefined, 30),
    refetchInterval: 5000,
  });

  const manifests = useMemo(
    () => manifestsQuery.data ?? [],
    [manifestsQuery.data],
  );
  const runs = useMemo(() => runsQuery.data ?? [], [runsQuery.data]);
  const allArtifacts = useMemo(
    () => allArtifactsQuery.data ?? [],
    [allArtifactsQuery.data],
  );
  const handoffSessions = useMemo(
    () => handoffSessionsQuery.data ?? [],
    [handoffSessionsQuery.data],
  );

  const filteredManifests = useMemo(() => {
    const q = catalogSearch.trim().toLowerCase();
    return manifests.filter((m) => {
      if (localOnlyFilter && !m.supports_local_only) return false;
      if (!q) return true;
      return (
        m.pipeline_id.toLowerCase().includes(q) ||
        m.display_name.toLowerCase().includes(q) ||
        m.description.toLowerCase().includes(q) ||
        m.aliases.some((a) => a.toLowerCase().includes(q))
      );
    });
  }, [manifests, catalogSearch, localOnlyFilter]);

  const effectivePipelineId =
    activePipelineId && manifests.some((m) => m.pipeline_id === activePipelineId)
      ? activePipelineId
      : manifests[0]?.pipeline_id ?? null;

  const selectedManifest = useMemo(
    () => manifests.find((m) => m.pipeline_id === effectivePipelineId) ?? null,
    [manifests, effectivePipelineId],
  );

  const currentInputs = useMemo(() => {
    if (!selectedManifest) return {};
    return {
      ...buildDefaultInputs(selectedManifest),
      ...(draftInputsByPipeline[selectedManifest.pipeline_id] ?? {}),
    };
  }, [selectedManifest, draftInputsByPipeline]);

  const effectiveRunId =
    activePipelineRunId && runs.some((r) => r.id === activePipelineRunId)
      ? activePipelineRunId
      : runs[0]?.id ?? null;

  const selectedRunBase = useMemo(
    () => runs.find((r) => r.id === effectiveRunId) ?? null,
    [runs, effectiveRunId],
  );

  const selectedRun: PipelineRun | null = useMemo(() => {
    if (!selectedRunBase) return null;
    const live = pipelineStageUpdates[selectedRunBase.id];
    if (!live) return selectedRunBase;
    return {
      ...selectedRunBase,
      status: live.status,
      current_stage: live.current_stage,
      progress_pct: live.progress_pct ?? selectedRunBase.progress_pct,
      error_message: live.error_message ?? selectedRunBase.error_message,
    };
  }, [selectedRunBase, pipelineStageUpdates]);

  const selectedRunManifest = useMemo(() => {
    if (!selectedRun) return selectedManifest;
    const pid = selectedRun.resolved_pipeline_id || selectedRun.pipeline_id;
    return manifests.find((m) => m.pipeline_id === pid) ?? selectedManifest;
  }, [selectedRun, manifests, selectedManifest]);

  const audioArtifacts = useMemo(
    () => allArtifacts.filter((a) => a.artifact_type === "audio"),
    [allArtifacts],
  );

  const filteredArtifacts = useMemo(() => {
    return allArtifacts.filter((art) => {
      if (artifactTypeFilter !== "all" && art.artifact_type !== artifactTypeFilter) {
        return false;
      }
      if (pinnedOnlyFilter && !art.pinned) {
        return false;
      }
      if (selectedRunArtifactsOnly && selectedRun && art.pipeline_run_id !== selectedRun.id) {
        return false;
      }
      return true;
    });
  }, [
    allArtifacts,
    artifactTypeFilter,
    pinnedOnlyFilter,
    selectedRunArtifactsOnly,
    selectedRun,
  ]);

  const selectedArtifact = useMemo(() => {
    if (selectedArtifactId) {
      const exact = filteredArtifacts.find((a) => a.id === selectedArtifactId);
      if (exact) return exact;
      const inAll = allArtifacts.find((a) => a.id === selectedArtifactId);
      if (inAll && !selectedRunArtifactsOnly && !pinnedOnlyFilter && artifactTypeFilter === "all") {
        return inAll;
      }
    }
    return filteredArtifacts[0] ?? null;
  }, [
    selectedArtifactId,
    filteredArtifacts,
    allArtifacts,
    selectedRunArtifactsOnly,
    pinnedOnlyFilter,
    artifactTypeFilter,
  ]);

  const runMutation = useMutation({
    mutationFn: async () => {
      if (!selectedManifest) {
        throw new Error("Не выбран шаблон пайплайна");
      }
      const required = selectedManifest.inputs_schema?.required ?? [];
      const props = selectedManifest.inputs_schema?.properties ?? {};
      const cleanedInputs: Record<string, unknown> = {};

      for (const [key, prop] of Object.entries(props)) {
        const rawVal = currentInputs[key];
        if (required.includes(key)) {
          const strVal = typeof rawVal === "string" ? rawVal.trim() : rawVal;
          if (strVal === "" || strVal === undefined || strVal === null) {
            throw new Error(`Заполните обязательное поле «${prop.title ?? key}»`);
          }
          if (
            prop.minLength !== undefined &&
            typeof strVal === "string" &&
            strVal.length < prop.minLength
          ) {
            throw new Error(
              `Поле «${prop.title ?? key}» должно содержать минимум ${prop.minLength} симв.`,
            );
          }
        }
        if (prop.type === "integer") {
          cleanedInputs[key] =
            typeof rawVal === "number" ? Math.round(rawVal) : Number(rawVal || 0);
        } else if (prop.type === "number") {
          cleanedInputs[key] = typeof rawVal === "number" ? rawVal : Number(rawVal || 0);
        } else if (prop.type === "boolean") {
          cleanedInputs[key] = Boolean(rawVal);
        } else {
          cleanedInputs[key] = rawVal ?? "";
        }
      }

      return apiClient.runPipeline(selectedManifest.pipeline_id, {
        project_id: attachActiveProject && activeProject ? activeProject.id : null,
        inputs: cleanedInputs,
      });
    },
    onSuccess: async (created) => {
      setFormError(null);
      setActionFeedback({
        kind: "ok",
        text: `Запущен пайплайн «${created.pipeline_id}» (run: ${created.id.slice(0, 8)})`,
      });
      setActivePipelineRunId(created.id);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] }),
        queryClient.invalidateQueries({ queryKey: ["artifacts"] }),
      ]);
    },
    onError: (err) => {
      setFormError(err instanceof Error ? err.message : "Ошибка запуска пайплайна");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (runId: string) => apiClient.cancelPipelineRun(runId),
    onSuccess: async () => {
      setActionFeedback({ kind: "ok", text: "Прогон пайплайна отменён" });
      await queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] });
    },
    onError: (err) => {
      setActionFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : "Ошибка отмены прогона",
      });
    },
  });

  const pinMutation = useMutation({
    mutationFn: ({ id, pinned }: { id: string; pinned: boolean }) =>
      apiClient.patchArtifactPin(id, pinned),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["artifacts"] }),
        queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] }),
      ]);
    },
    onError: (err) => {
      setActionFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : "Не удалось обновить статус закрепления",
      });
    },
  });

  const obsidianSaveMutation = useMutation({
    mutationFn: (artifact: Artifact) =>
      apiClient.saveArtifactToObsidian(artifact.id, {
        title: artifact.filename,
        tags: ["pipeline-artifact", artifact.artifact_type],
      }),
    onSuccess: async (res) => {
      setActionFeedback({
        kind: "ok",
        text: `Артефакт сохранён в Obsidian Vault: ${res.rel_path}`,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] }),
        queryClient.invalidateQueries({ queryKey: ["obsidian-status"] }),
      ]);
    },
    onError: (err) => {
      setActionFeedback({
        kind: "error",
        text:
          err instanceof Error
            ? err.message
            : "Не удалось сохранить артефакт в Obsidian Vault",
      });
    },
  });

  const handleDownloadArtifact = async (artifact: Artifact) => {
    try {
      const { blob, filename } = await apiClient.fetchArtifactBlob(artifact.id, false);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || artifact.filename || `artifact-${artifact.id}`;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setActionFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : "Ошибка скачивания артефакта",
      });
    }
  };

  const updateInputValue = (field: string, value: unknown) => {
    if (!selectedManifest) return;
    const pid = selectedManifest.pipeline_id;
    setDraftInputsByPipeline((prev) => ({
      ...prev,
      [pid]: {
        ...(prev[pid] ?? {}),
        [field]: value,
      },
    }));
  };

  const renderSchemaField = (
    key: string,
    prop: PipelineInputPropertySchema,
    isRequired: boolean,
  ) => {
    const val = currentInputs[key];
    const label = prop.title || key;

    // Special selector for audio_transcribe_to_md `source_artifact_id`
    if (key === "source_artifact_id") {
      const strVal = typeof val === "string" ? val : "";
      return (
        <div key={key} className="space-y-1.5">
          <label className="block text-xs font-medium text-hub-text">
            {label} {isRequired && <span className="text-[#8C4A28]">*</span>}
          </label>
          <GlassSelect
            ariaLabel={label}
            size="md"
            value={audioArtifacts.some((a) => a.id === strVal) ? strVal : ""}
            onChange={(next) => updateInputValue(key, next)}
            options={[
              {
                value: "",
                label: "Не выбрано (демо-синтез или ручной ID)",
              },
              ...audioArtifacts.map((art) => ({
                value: art.id,
                label: `${art.filename} · ${formatBytes(art.size_bytes)}`,
                description: art.id.slice(0, 8),
              })),
            ]}
            className="w-full"
          />
          <input
            type="text"
            value={strVal}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder="Либо вставьте artifact_id вручную"
            className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-[11px] placeholder:text-hub-textMuted"
          />
          {prop.description && (
            <p className="text-[11px] text-hub-textMuted">{prop.description}</p>
          )}
        </div>
      );
    }

    if (prop.type === "boolean") {
      return (
        <div
          key={key}
          className="glass-code-surface rounded-xl px-3.5 py-2.5"
        >
          <GlassCheckbox
            checked={Boolean(val)}
            onChange={(checked) => updateInputValue(key, checked)}
            label={label}
            description={prop.description}
          />
        </div>
      );
    }

    if (Array.isArray(prop.enum) && prop.enum.length > 0) {
      return (
        <div key={key} className="space-y-1">
          <label className="block text-xs font-medium text-hub-text">
            {label} {isRequired && <span className="text-[#8C4A28]">*</span>}
          </label>
          <GlassSelect
            ariaLabel={label}
            size="md"
            value={String(val ?? prop.enum[0])}
            onChange={(next) => updateInputValue(key, next)}
            options={prop.enum.map((opt) => ({
              value: String(opt),
              label: String(opt),
            }))}
            className="w-full"
          />
          {prop.description && (
            <p className="text-[11px] text-hub-textMuted">{prop.description}</p>
          )}
        </div>
      );
    }

    if (prop.type === "integer" || prop.type === "number") {
      return (
        <div key={key} className="space-y-1">
          <label className="block text-xs font-medium text-hub-text">
            {label} {isRequired && <span className="text-[#8C4A28]">*</span>}
            {prop.minimum !== undefined && prop.maximum !== undefined && (
              <span className="tabular-nums ml-1.5 text-[10px] text-hub-textMuted">
                ({prop.minimum}..{prop.maximum})
              </span>
            )}
          </label>
          <input
            type="number"
            value={typeof val === "number" ? val : Number(val ?? 0)}
            min={prop.minimum}
            max={prop.maximum}
            step={prop.type === "number" ? 0.05 : 1}
            onChange={(e) =>
              updateInputValue(
                key,
                prop.type === "integer"
                  ? parseInt(e.target.value || "0", 10)
                  : parseFloat(e.target.value || "0"),
              )
            }
            className="glass-input tabular-nums w-full rounded-xl px-3 py-2 text-xs"
          />
          {prop.description && (
            <p className="text-[11px] text-hub-textMuted">{prop.description}</p>
          )}
        </div>
      );
    }

    const isMultiline =
      isRequired ||
      ["topic", "text", "concept", "research_question", "mood_idea"].includes(key) ||
      (prop.minLength ?? 0) >= 3;

    return (
      <div key={key} className="space-y-1">
        <label className="block text-xs font-medium text-hub-text">
          {label} {isRequired && <span className="text-[#8C4A28]">*</span>}
        </label>
        {isMultiline ? (
          <textarea
            rows={3}
            value={typeof val === "string" ? val : ""}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder={prop.description || `Введите ${label.toLowerCase()}...`}
            className="glass-input w-full rounded-xl px-3 py-2 text-xs placeholder:text-hub-textMuted"
          />
        ) : (
          <input
            type="text"
            value={typeof val === "string" ? val : ""}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder={prop.description || ""}
            className="glass-input w-full rounded-xl px-3 py-2 text-xs placeholder:text-hub-textMuted"
          />
        )}
        {prop.description && (
          <p className="text-[11px] text-hub-textMuted">{prop.description}</p>
        )}
      </div>
    );
  };

  const completedStagesSet = useMemo(() => {
    const raw = selectedRun?.stage_outputs?.completed_stages;
    return new Set(Array.isArray(raw) ? raw.map((s) => String(s)) : []);
  }, [selectedRun?.stage_outputs]);

  const stageDetailsMap = useMemo(() => {
    const raw = selectedRun?.stage_outputs?.stage_details;
    if (raw && typeof raw === "object") {
      return raw as Record<string, unknown>;
    }
    return {};
  }, [selectedRun?.stage_outputs]);

  const selectedRunHandoffSessions: HandoffSession[] = useMemo(() => {
    if (!selectedRun) return [];
    return handoffSessions.filter((s) => s.pipeline_run_id === selectedRun.id);
  }, [handoffSessions, selectedRun]);

  const runLiveEvents = selectedRun
    ? pipelineStageHistory[selectedRun.id] ?? []
    : [];

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-transparent lg:flex-row">
      {/* Left Column: Pipeline Templates + Run History */}
      <aside className="flex w-full shrink-0 flex-col border-b border-[#B8A898]/25 bg-white/25 lg:w-80 xl:w-96 lg:border-b-0 lg:border-r">
        <div className="border-b border-[#B8A898]/25 p-3.5">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-[#8C4A28]" />
              <h2 className="text-xs font-semibold uppercase tracking-wide text-hub-text">
                Шаблоны ({manifests.length})
              </h2>
            </div>
            <button
              type="button"
              onClick={() =>
                void Promise.all([
                  queryClient.invalidateQueries({ queryKey: ["pipelines"] }),
                  queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] }),
                  queryClient.invalidateQueries({ queryKey: ["artifacts"] }),
                ])
              }
              title="Обновить каталоги и артефакты"
              className="topbar-glass-pill tactile-btn rounded-xl p-1.5 text-hub-textSecondary hover:text-hub-text"
            >
              <RefreshCw className="h-3.5 w-3.5 text-[#8C4A28]" />
            </button>
          </div>

          <input
            type="text"
            value={catalogSearch}
            onChange={(e) => setCatalogSearch(e.target.value)}
            placeholder="Поиск шаблона (слайды, TTS, ASR...)"
            className="glass-input mb-2.5 w-full rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
          />

          <GlassCheckbox
            checked={localOnlyFilter}
            onChange={setLocalOnlyFilter}
            label="Только офлайн-шаблоны"
            title="Показывать только шаблоны с поддержкой офлайн-режима (supports_local_only)"
          />
        </div>

        <div className="max-h-[44%] space-y-2 overflow-y-auto border-b border-[#B8A898]/25 p-3">
          {manifestsQuery.isLoading ? (
            <div className="py-6 text-center text-xs text-hub-textMuted">
              Загрузка шаблонов пайплайнов...
            </div>
          ) : filteredManifests.length === 0 ? (
            <div className="glass-code-surface rounded-xl p-4 text-center text-xs text-hub-textMuted">
              Шаблоны не найдены.
            </div>
          ) : (
            filteredManifests.map((manifest) => {
              const isSelected = selectedManifest?.pipeline_id === manifest.pipeline_id;
              return (
                <button
                  key={manifest.pipeline_id}
                  type="button"
                  onClick={() => {
                    setActivePipelineId(manifest.pipeline_id);
                    setFormError(null);
                  }}
                  className={`w-full rounded-2xl border p-3 text-left transition ${
                    isSelected
                      ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] ring-1 ring-[#B56840]/20"
                      : "border-white/60 bg-white/45 hover:border-[#B56840]/35 hover:bg-white/65"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-semibold leading-snug text-hub-text">
                      {manifest.display_name}
                    </span>
                    <span
                      className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        manifest.supports_local_only
                          ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                          : "border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]"
                      }`}
                    >
                      {manifest.supports_local_only ? "Локально" : "Гибрид"}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-hub-textSecondary">
                    {manifest.description}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px] text-hub-textSecondary">
                    <span className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/75 px-2 py-0.5">
                      {CATEGORY_LABELS[manifest.category_id] ?? `Категория ${manifest.category_id}`}
                    </span>
                    <span className="rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.1)] px-2 py-0.5 font-mono font-medium text-[#8C4A28]">
                      → {manifest.output_artifact_type}
                    </span>
                    <span className="tabular-nums text-hub-textMuted">
                      {manifest.stages.length} ст.
                    </span>
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Run History */}
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center justify-between border-b border-[#B8A898]/25 px-3.5 py-2">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-hub-textMuted">
              История прогонов ({runs.length})
            </span>
          </div>
          <div className="flex-1 space-y-1.5 overflow-y-auto p-3">
            {runs.length === 0 ? (
              <div className="glass-code-surface rounded-xl p-4 text-center text-xs text-hub-textMuted">
                Пока нет запусков. Выберите шаблон и нажмите «Запустить».
              </div>
            ) : (
              runs.map((run) => {
                const live = pipelineStageUpdates[run.id];
                const effectiveStatus = live?.status ?? run.status;
                const effectivePct = live?.progress_pct ?? run.progress_pct;
                const meta = runStatusMeta(effectiveStatus);
                const isSelected = selectedRun?.id === run.id;

                return (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => {
                      setActivePipelineRunId(run.id);
                      if (run.resolved_pipeline_id || run.pipeline_id) {
                        setActivePipelineId(run.resolved_pipeline_id || run.pipeline_id);
                      }
                    }}
                    className={`w-full rounded-xl border p-2.5 text-left transition ${
                      isSelected
                        ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)]"
                        : "border-white/55 bg-white/40 hover:border-[#B56840]/35 hover:bg-white/60"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[11px] font-semibold text-hub-text">
                        {run.resolved_pipeline_id || run.pipeline_id}
                      </span>
                      <span
                        className={`shrink-0 rounded-full border px-2 py-0.5 text-[9px] font-semibold ${meta.badgeClass}`}
                      >
                        {meta.label}
                      </span>
                    </div>
                    <div className="tabular-nums mt-1 flex items-center justify-between text-[10px] text-hub-textMuted">
                      <span>
                        #{run.id.slice(0, 8)} · {effectivePct}%
                      </span>
                      <span>
                        {new Date(run.created_at).toLocaleTimeString("ru-RU", {
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                        })}
                      </span>
                    </div>
                    <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#DDD4CA]">
                      <div
                        className={`h-full transition-all ${
                          effectiveStatus === "COMPLETED"
                            ? "bg-emerald-600"
                            : effectiveStatus === "FAILED" ||
                                effectiveStatus === "QUALITY_GATE_FAILED"
                              ? "bg-rose-600"
                              : "bg-[#B56840]"
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, effectivePct))}%` }}
                      />
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      </aside>

      {/* Main Workspace: Dynamic Form + Live Stages + Artifact Gallery */}
      <div className="min-w-0 flex-1 space-y-5 overflow-y-auto p-6">
        {actionFeedback && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs ${
              actionFeedback.kind === "ok"
                ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                : "border-hub-err/30 bg-hub-errBg text-hub-err"
            }`}
          >
            <span>{actionFeedback.text}</span>
            <button
              type="button"
              onClick={() => setActionFeedback(null)}
              className="text-hub-textMuted hover:text-hub-text"
            >
              ✕
            </button>
          </div>
        )}

        {/* Top Grid: Launch Form (Left) & Live Stage Progress (Right) */}
        <div className="motion-stagger grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* Dynamic Form Card */}
          <section className="glass-inner-card rounded-[20px] p-5 xl:col-span-6">
            {selectedManifest ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[#B8A898]/25 pb-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Sparkles className="h-4 w-4 text-[#8C4A28]" />
                      <h3 className="text-sm font-semibold text-hub-text">
                        {selectedManifest.display_name}
                      </h3>
                      <span
                        title={`supports_local_only: ${String(selectedManifest.supports_local_only)}`}
                        className={`rounded-full border px-2.5 py-0.5 text-[10px] font-medium ${
                          selectedManifest.supports_local_only
                            ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                            : "border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]"
                        }`}
                      >
                        {selectedManifest.supports_local_only
                          ? "Офлайн-режим"
                          : "Гибридный режим"}
                      </span>
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-hub-textSecondary">
                      {selectedManifest.description}
                    </p>
                  </div>
                </div>

                {formError && (
                  <div className="rounded-xl border border-hub-err/30 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
                    {formError}
                  </div>
                )}

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    runMutation.mutate();
                  }}
                  className="space-y-3"
                >
                  {Object.entries(selectedManifest.inputs_schema?.properties ?? {}).map(
                    ([key, prop]) =>
                      renderSchemaField(
                        key,
                        prop,
                        (selectedManifest.inputs_schema?.required ?? []).includes(key),
                      ),
                  )}

                  {activeProject && (
                    <GlassCheckbox
                      checked={attachActiveProject}
                      onChange={setAttachActiveProject}
                      label={`Привязать к проекту «${activeProject.name}»`}
                    />
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                    <div
                      title={`Алиасы: ${
                        selectedManifest.aliases.length > 0
                          ? selectedManifest.aliases.join(", ")
                          : selectedManifest.pipeline_id
                      }`}
                      className="truncate text-[11px] text-hub-textMuted"
                    >
                      Команда:{" "}
                      <span className="font-mono text-hub-textSecondary">
                        {selectedManifest.aliases[0] ?? selectedManifest.pipeline_id}
                      </span>
                    </div>
                    <button
                      type="submit"
                      disabled={runMutation.isPending}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs disabled:opacity-50"
                    >
                      {runMutation.isPending ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {runMutation.isPending
                          ? "Запуск..."
                          : "Запустить пайплайн"}
                      </span>
                    </button>
                  </div>
                </form>
              </div>
            ) : (
              <div className="py-12 text-center text-xs text-hub-textMuted">
                Выберите шаблон пайплайна из каталога слева.
              </div>
            )}
          </section>

          {/* Live Progress Card */}
          <section className="glass-inner-card rounded-[20px] p-5 xl:col-span-6">
            <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2 border-b border-[#B8A898]/25 pb-3">
              <div>
                <h3
                  title="Stage → Transform → Quality Gate → Artifact Store"
                  className="text-sm font-semibold text-hub-text"
                >
                  Этапы выполнения
                </h3>
                <p
                  title={
                    selectedRun
                      ? `Движок: ${String(selectedRun.stage_outputs?.engine_mode ?? "mock_pipeline_runner")}`
                      : undefined
                  }
                  className="tabular-nums text-[11px] text-hub-textMuted"
                >
                  {selectedRun
                    ? `Запуск #${selectedRun.id.slice(0, 8)}`
                    : "Выберите или запустите пайплайн для отслеживания этапов"}
                </p>
              </div>

              {selectedRun && (
                <div className="flex items-center gap-2">
                  <span
                    className={`tabular-nums rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                      runStatusMeta(selectedRun.status).badgeClass
                    }`}
                  >
                    {runStatusMeta(selectedRun.status).label} ({selectedRun.progress_pct}%)
                  </span>
                  {["PENDING", "RUNNING", "AWAITING_HANDOFF"].includes(
                    selectedRun.status,
                  ) && (
                    <button
                      type="button"
                      disabled={cancelMutation.isPending}
                      onClick={() => cancelMutation.mutate(selectedRun.id)}
                      className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1 text-[11px] font-medium text-hub-err hover:opacity-90 disabled:opacity-50"
                    >
                      <Square className="h-3 w-3" />
                      <span>Отмена</span>
                    </button>
                  )}
                </div>
              )}
            </div>

            {selectedRun && (
              <div className="mb-3.5 space-y-2.5">
                <div className="h-2 w-full overflow-hidden rounded-full bg-[#DDD4CA]">
                  <div
                    className={`h-full transition-all duration-300 ${
                      selectedRun.status === "COMPLETED"
                        ? "bg-emerald-600"
                        : selectedRun.status === "FAILED" ||
                            selectedRun.status === "QUALITY_GATE_FAILED"
                          ? "bg-rose-600"
                          : selectedRun.status === "AWAITING_HANDOFF"
                            ? "bg-amber-600"
                            : "bg-[#B56840]"
                    }`}
                    style={{
                      width: `${Math.min(100, Math.max(0, selectedRun.progress_pct))}%`,
                    }}
                  />
                </div>
                {selectedRun.error_message && (
                  <div className="rounded-xl border border-hub-err/30 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
                    {selectedRun.error_message}
                  </div>
                )}
                {selectedRun.status === "AWAITING_HANDOFF" && (
                  <div className="rounded-xl border border-amber-700/30 bg-hub-warnBg px-3 py-2 text-xs text-hub-warn">
                    Пайплайн ожидает подтверждения пользователя через браузерное
                    расширение (Контур D).
                    {selectedRunHandoffSessions.length > 0 && (
                      <div className="mt-1.5 space-y-1 text-[11px]">
                        {selectedRunHandoffSessions.map((hs) => {
                          const liveHs = handoffStatusUpdates[hs.id];
                          return (
                            <div key={hs.id} className="font-mono">
                              • Сессия {hs.id.slice(0, 8)} ({hs.target_site}):{" "}
                              {liveHs?.status ?? hs.status}
                              {liveHs?.detail ? ` — ${liveHs.detail}` : ""}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Stage cards from manifest */}
            <div className="space-y-2">
              {(selectedRunManifest?.stages ?? []).map((stage, index) => {
                const isDone =
                  selectedRun?.status === "COMPLETED" ||
                  completedStagesSet.has(stage.stage_id);
                const isActive =
                  selectedRun &&
                  !isDone &&
                  selectedRun.current_stage === stage.stage_id &&
                  ["RUNNING", "AWAITING_HANDOFF", "PENDING"].includes(selectedRun.status);
                const isFailed =
                  selectedRun &&
                  selectedRun.current_stage === stage.stage_id &&
                  (selectedRun.status === "FAILED" ||
                    selectedRun.status === "QUALITY_GATE_FAILED");
                const stageMeta = stageDetailsMap[stage.stage_id];

                return (
                  <div
                    key={stage.stage_id}
                    className={`rounded-xl border px-3.5 py-2.5 text-xs transition ${
                      isFailed
                        ? "border-hub-err/35 bg-hub-errBg/80"
                        : isDone
                          ? "border-hub-ok/25 bg-hub-okBg/70"
                          : isActive
                            ? "border-[#B56840]/55 bg-[rgba(181,104,64,0.1)]"
                            : "glass-code-surface"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {isFailed ? (
                          <XCircle className="h-4 w-4 shrink-0 text-hub-err" />
                        ) : isDone ? (
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-hub-ok" />
                        ) : isActive ? (
                          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#8C4A28]" />
                        ) : (
                          <Clock className="h-4 w-4 shrink-0 text-hub-textMuted" />
                        )}
                        <span className="font-semibold text-hub-text">
                          {index + 1}. {stage.title}
                        </span>
                      </div>
                      <span className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/75 px-2 py-0.5 font-mono text-[10px] text-hub-textSecondary">
                        {stage.stage_type}
                      </span>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 pl-6 text-[10px]">
                      {stage.primary_target && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2 py-0.5 font-mono text-hub-textSecondary">
                          <Cpu className="h-3 w-3 text-[#8C4A28]" />
                          {stage.primary_target}
                        </span>
                      )}
                      {stage.transform && stage.transform.engine !== "none" && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[#8C4A28]">
                          <Wrench className="h-3 w-3" />
                          {stage.transform.engine}
                        </span>
                      )}
                      {stage.quality_gate && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-amber-700/25 bg-hub-warnBg px-2 py-0.5 text-hub-warn">
                          <ShieldCheck className="h-3 w-3" />
                          Gate ≥ {stage.quality_gate.min_score}
                        </span>
                      )}
                      {stage.save_as_artifact && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-hub-ok/25 bg-hub-okBg px-2 py-0.5 text-hub-ok">
                          Артефакт
                        </span>
                      )}
                    </div>

                    {stageMeta !== undefined && (
                      <div className="mt-1.5 pl-6 font-mono text-[10px] text-hub-textMuted">
                        {typeof stageMeta === "string"
                          ? stageMeta
                          : JSON.stringify(stageMeta)}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {runLiveEvents.length > 0 && (
              <details className="glass-code-surface mt-3 rounded-xl p-3">
                <summary className="cursor-pointer text-[11px] font-semibold text-hub-textSecondary hover:text-hub-text">
                  Журнал событий этапа ({runLiveEvents.length})
                </summary>
                <div className="mt-2 max-h-24 space-y-1 overflow-y-auto font-mono text-[10px] text-hub-textSecondary">
                  {runLiveEvents.map((ev, i) => (
                    <div key={`${ev.current_stage}-${i}`}>
                      [{ev.progress_pct ?? 0}%] {ev.status} · {ev.stage_title ?? ev.current_stage}
                      {ev.detail ? ` — ${ev.detail}` : ""}
                    </div>
                  ))}
                </div>
              </details>
            )}
          </section>
        </div>

        {/* Artifact Gallery & Preview */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#B8A898]/25 pb-3">
            <div>
              <h3 className="text-sm font-semibold text-hub-text">
                Галерея артефактов ({filteredArtifacts.length} из {allArtifacts.length})
              </h3>
              <p className="mt-0.5 text-[11px] text-hub-textSecondary">
                Предпросмотр, закрепление, скачивание и экспорт результатов в Obsidian Vault.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="inline-flex items-center gap-1.5">
                <Filter className="h-3.5 w-3.5 text-[#8C4A28]" />
                <GlassSelect
                  ariaLabel="Фильтр типа артефактов"
                  size="sm"
                  align="right"
                  value={artifactTypeFilter}
                  onChange={setArtifactTypeFilter}
                  options={ARTIFACT_FILTER_OPTIONS}
                />
              </div>

              <div className="glass-code-surface rounded-xl px-2.5 py-1.5">
                <GlassCheckbox
                  checked={pinnedOnlyFilter}
                  onChange={setPinnedOnlyFilter}
                  label="Закреплённые"
                />
              </div>

              {selectedRun && (
                <div className="glass-code-surface rounded-xl px-2.5 py-1.5">
                  <GlassCheckbox
                    checked={selectedRunArtifactsOnly}
                    onChange={setSelectedRunArtifactsOnly}
                    label={`Запуск #${selectedRun.id.slice(0, 8)}`}
                  />
                </div>
              )}
            </div>
          </div>

          <div className="motion-stagger grid grid-cols-1 gap-4 xl:grid-cols-12">
            {/* Artifact List */}
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1 xl:col-span-5">
              {filteredArtifacts.length === 0 ? (
                <div className="glass-code-surface rounded-xl p-8 text-center text-xs text-hub-textMuted">
                  Нет артефактов под текущие фильтры. Запустите любой шаблон
                  (слайды, озвучку или транскрибацию).
                </div>
              ) : (
                filteredArtifacts.map((art) => {
                  const isActive = selectedArtifact?.id === art.id;
                  return (
                    <div
                      key={art.id}
                      onClick={() => setSelectedArtifactId(art.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelectedArtifactId(art.id);
                        }
                      }}
                      className={`cursor-pointer rounded-2xl border p-3.5 transition ${
                        isActive
                          ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] ring-1 ring-[#B56840]/20"
                          : "border-white/55 bg-white/45 hover:border-[#B56840]/35 hover:bg-white/65"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          {artifactTypeIcon(art.artifact_type)}
                          <div className="min-w-0">
                            <div className="truncate text-xs font-semibold text-hub-text">
                              {art.filename || art.id}
                            </div>
                            <div className="tabular-nums text-[10px] text-hub-textMuted">
                              {art.artifact_type} · {formatBytes(art.size_bytes)} ·{" "}
                              {new Date(art.created_at).toLocaleString("ru-RU")}
                            </div>
                          </div>
                        </div>
                        {art.pinned && (
                          <span className="shrink-0 rounded-full border border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] px-2 py-0.5 text-[9px] font-semibold text-[#8C4A28]">
                            PIN
                          </span>
                        )}
                      </div>

                      <div
                        className="mt-2.5 flex flex-wrap items-center gap-1.5"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          onClick={() => setSelectedArtifactId(art.id)}
                          className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium text-hub-text"
                        >
                          <Eye className="h-3 w-3 text-[#8C4A28]" />
                          <span>Превью</span>
                        </button>
                        <button
                          type="button"
                          disabled={pinMutation.isPending}
                          onClick={() =>
                            pinMutation.mutate({ id: art.id, pinned: !art.pinned })
                          }
                          className={`tactile-btn inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
                            art.pinned
                              ? "border-[#B56840]/45 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]"
                              : "topbar-glass-pill text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          {art.pinned ? (
                            <>
                              <PinOff className="h-3 w-3" />
                              <span>Открепить</span>
                            </>
                          ) : (
                            <>
                              <Pin className="h-3 w-3" />
                              <span>Закрепить</span>
                            </>
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDownloadArtifact(art)}
                          className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium text-hub-text"
                        >
                          <Download className="h-3 w-3 text-[#8C4A28]" />
                          <span>Скачать</span>
                        </button>
                        <button
                          type="button"
                          disabled={obsidianSaveMutation.isPending}
                          onClick={() => obsidianSaveMutation.mutate(art)}
                          className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-hub-ok/25 bg-hub-okBg px-2.5 py-1 text-[11px] font-medium text-hub-ok"
                        >
                          <BookOpen className="h-3 w-3" />
                          <span>В Obsidian</span>
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {/* Preview Pane */}
            <div className="glass-code-surface rounded-[18px] p-4 xl:col-span-7">
              {selectedArtifact ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#B8A898]/25 pb-2.5">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        {artifactTypeIcon(selectedArtifact.artifact_type)}
                        <h4
                          title={`ID: ${selectedArtifact.id} · SHA-256: ${selectedArtifact.sha256}`}
                          className="truncate text-xs font-semibold text-hub-text"
                        >
                          {selectedArtifact.filename}
                        </h4>
                      </div>
                      <div
                        title={`ID: ${selectedArtifact.id} · SHA-256: ${selectedArtifact.sha256}`}
                        className="tabular-nums mt-0.5 text-[11px] text-hub-textMuted"
                      >
                        {selectedArtifact.mime_type} · {formatBytes(selectedArtifact.size_bytes)}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleDownloadArtifact(selectedArtifact)}
                        className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-[11px] font-medium text-hub-text"
                      >
                        <Download className="h-3.5 w-3.5 text-[#8C4A28]" />
                        <span>Скачать</span>
                      </button>
                      <button
                        type="button"
                        disabled={obsidianSaveMutation.isPending}
                        onClick={() => obsidianSaveMutation.mutate(selectedArtifact)}
                        className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[11px] disabled:opacity-50"
                      >
                        <BookOpen className="h-3.5 w-3.5" />
                        <span>Сохранить в Obsidian</span>
                      </button>
                    </div>
                  </div>

                  <ArtifactPreviewBox
                    key={selectedArtifact.id}
                    apiClient={apiClient}
                    artifact={selectedArtifact}
                    onDownload={(art) => void handleDownloadArtifact(art)}
                  />
                </div>
              ) : (
                <div className="flex h-64 items-center justify-center text-xs text-hub-textMuted">
                  Выберите артефакт слева для предпросмотра.
                </div>
              )}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
