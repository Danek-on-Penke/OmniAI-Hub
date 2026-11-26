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

const ARTIFACT_FILTER_OPTIONS: { id: "all" | ArtifactType; label: string }[] = [
  { id: "all", label: "Все типы" },
  { id: "html", label: "HTML Слайды" },
  { id: "markdown", label: "Markdown" },
  { id: "audio", label: "Аудио (.wav)" },
  { id: "image", label: "Изображения (.svg)" },
  { id: "pdf", label: "PDF" },
  { id: "json", label: "JSON" },
  { id: "video", label: "Видео" },
  { id: "3d_model", label: "3D" },
  { id: "pptx", label: "PPTX" },
  { id: "stems_bundle", label: "Stems" },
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
        badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
      };
    case "RUNNING":
      return {
        label: "Выполняется",
        badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
      };
    case "AWAITING_HANDOFF":
      return {
        label: "Ожидает Browser Handoff",
        badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-200",
      };
    case "QUALITY_GATE_FAILED":
      return {
        label: "Quality Gate Failed",
        badgeClass: "border-rose-500/40 bg-rose-500/15 text-rose-300",
      };
    case "FAILED":
      return {
        label: "Ошибка",
        badgeClass: "border-rose-500/40 bg-rose-500/15 text-rose-300",
      };
    case "CANCELLED":
      return {
        label: "Отменён",
        badgeClass: "border-slate-500/40 bg-slate-500/15 text-slate-300",
      };
    default:
      return {
        label: "В очереди",
        badgeClass: "border-slate-500/40 bg-slate-700/30 text-slate-300",
      };
  }
}

function artifactTypeIcon(type: ArtifactType) {
  switch (type) {
    case "html":
      return <FileCode2 className="h-4 w-4 text-sky-400" />;
    case "markdown":
      return <FileText className="h-4 w-4 text-emerald-400" />;
    case "audio":
    case "stems_bundle":
      return <Volume2 className="h-4 w-4 text-violet-400" />;
    case "image":
      return <ImageIcon className="h-4 w-4 text-amber-400" />;
    case "json":
      return <FileJson className="h-4 w-4 text-cyan-400" />;
    default:
      return <FileText className="h-4 w-4 text-slate-400" />;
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
      <div className="flex h-64 items-center justify-center rounded-lg border border-hub-border bg-[#0b1019] text-xs text-slate-400">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-hub-accent" />
        Загрузка предпросмотра ({artifact.filename})...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-200">
        Ошибка загрузки предпросмотра: {error}
      </div>
    );
  }

  if (artifact.artifact_type === "html" && textContent !== null) {
    return (
      <div className="space-y-2">
        <div className="text-[11px] text-slate-400">
          Изолированный sandbox-превью слайдов / HTML (`sandbox=&quot;allow-scripts&quot;`):
        </div>
        <iframe
          sandbox="allow-scripts"
          srcDoc={textContent}
          title={artifact.filename || artifact.id}
          className="h-[460px] w-full rounded-lg border border-hub-border bg-white"
        />
      </div>
    );
  }

  if (artifact.artifact_type === "markdown" && textContent !== null) {
    return (
      <div className="max-h-[460px] overflow-y-auto rounded-lg border border-hub-border bg-[#0b1019] p-4">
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
      <pre className="max-h-[460px] overflow-auto rounded-lg border border-hub-border bg-[#0b1019] p-3 font-mono text-[11px] leading-relaxed text-emerald-200">
        {formatted}
      </pre>
    );
  }

  if (artifact.artifact_type === "audio" && blobUrl) {
    return (
      <div className="space-y-3 rounded-lg border border-hub-border bg-[#0b1019] p-4">
        <div className="flex items-center gap-2 text-xs font-medium text-slate-200">
          <Volume2 className="h-4 w-4 text-violet-400" />
          <span>{artifact.filename}</span>
          <span className="text-[11px] text-slate-400">
            ({formatBytes(artifact.size_bytes)})
          </span>
        </div>
        <audio controls src={blobUrl} className="w-full" />
      </div>
    );
  }

  if (artifact.artifact_type === "image" && blobUrl) {
    return (
      <div className="flex max-h-[460px] items-center justify-center overflow-auto rounded-lg border border-hub-border bg-[#0b1019] p-3">
        <img
          src={blobUrl}
          alt={artifact.filename}
          className="max-h-[430px] max-w-full rounded object-contain"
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
          className="h-[460px] w-full rounded-lg border border-hub-border bg-slate-950"
        />
      </div>
    );
  }

  if (artifact.artifact_type === "video" && blobUrl) {
    return (
      <video
        controls
        src={blobUrl}
        className="max-h-[460px] w-full rounded-lg border border-hub-border bg-black"
      />
    );
  }

  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-hub-border bg-[#0b1019] p-4 text-xs text-slate-300">
      <div>
        Файл <code className="text-slate-100">{artifact.filename}</code> (
        {artifact.mime_type}, {formatBytes(artifact.size_bytes)}) готов к
        скачиванию.
      </div>
      <button
        type="button"
        onClick={() => onDownload(artifact)}
        className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-hub-accentHover"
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
          <label className="block text-xs font-medium text-slate-200">
            {label} {isRequired && <span className="text-rose-400">*</span>}
          </label>
          <select
            value={audioArtifacts.some((a) => a.id === strVal) ? strVal : ""}
            onChange={(e) => updateInputValue(key, e.target.value)}
            className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-2 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
          >
            <option value="">
              — Не выбрано (демо-синтез или ручной ID ниже) —
            </option>
            {audioArtifacts.map((art) => (
              <option key={art.id} value={art.id}>
                {art.filename} · {formatBytes(art.size_bytes)} ({art.id.slice(0, 8)})
              </option>
            ))}
          </select>
          <input
            type="text"
            value={strVal}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder="Либо вставьте artifact_id вручную"
            className="w-full rounded-lg border border-hub-border bg-[#0b1019] px-2.5 py-1.5 font-mono text-[11px] text-slate-300 focus:border-hub-accent focus:outline-none"
          />
          {prop.description && (
            <p className="text-[11px] text-slate-400">{prop.description}</p>
          )}
        </div>
      );
    }

    if (prop.type === "boolean") {
      return (
        <label
          key={key}
          className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-hub-border/70 bg-[#0b1019] px-3 py-2.5 hover:border-slate-600"
        >
          <input
            type="checkbox"
            checked={Boolean(val)}
            onChange={(e) => updateInputValue(key, e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-600 bg-hub-bg text-hub-accent focus:ring-hub-accent"
          />
          <span className="min-w-0">
            <span className="block text-xs font-medium text-slate-200">
              {label}
            </span>
            {prop.description && (
              <span className="block text-[11px] text-slate-400">
                {prop.description}
              </span>
            )}
          </span>
        </label>
      );
    }

    if (Array.isArray(prop.enum) && prop.enum.length > 0) {
      return (
        <div key={key} className="space-y-1">
          <label className="block text-xs font-medium text-slate-200">
            {label} {isRequired && <span className="text-rose-400">*</span>}
          </label>
          <select
            value={String(val ?? prop.enum[0])}
            onChange={(e) => updateInputValue(key, e.target.value)}
            className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-2 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
          >
            {prop.enum.map((opt) => (
              <option key={String(opt)} value={String(opt)}>
                {String(opt)}
              </option>
            ))}
          </select>
          {prop.description && (
            <p className="text-[11px] text-slate-400">{prop.description}</p>
          )}
        </div>
      );
    }

    if (prop.type === "integer" || prop.type === "number") {
      return (
        <div key={key} className="space-y-1">
          <label className="block text-xs font-medium text-slate-200">
            {label} {isRequired && <span className="text-rose-400">*</span>}
            {prop.minimum !== undefined && prop.maximum !== undefined && (
              <span className="ml-1.5 text-[10px] text-slate-400">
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
            className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-2 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
          />
          {prop.description && (
            <p className="text-[11px] text-slate-400">{prop.description}</p>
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
        <label className="block text-xs font-medium text-slate-200">
          {label} {isRequired && <span className="text-rose-400">*</span>}
        </label>
        {isMultiline ? (
          <textarea
            rows={3}
            value={typeof val === "string" ? val : ""}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder={prop.description || `Введите ${label.toLowerCase()}...`}
            className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
          />
        ) : (
          <input
            type="text"
            value={typeof val === "string" ? val : ""}
            onChange={(e) => updateInputValue(key, e.target.value)}
            placeholder={prop.description || ""}
            className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
          />
        )}
        {prop.description && (
          <p className="text-[11px] text-slate-400">{prop.description}</p>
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
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-hub-bg lg:flex-row">
      {/* Left Column: 7 Pipeline Templates + Run History */}
      <aside className="flex w-full shrink-0 flex-col border-b border-hub-border bg-hub-panel lg:w-80 xl:w-96 lg:border-b-0 lg:border-r">
        <div className="border-b border-hub-border p-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-hub-accent" />
              <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-100">
                Шаблоны пайплайнов ({manifests.length})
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
              className="rounded-md border border-hub-border p-1 text-slate-400 hover:bg-hub-elevated hover:text-white"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>

          <input
            type="text"
            value={catalogSearch}
            onChange={(e) => setCatalogSearch(e.target.value)}
            placeholder="Поиск шаблона (слайды, TTS, ASR...)"
            className="mb-2 w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
          />

          <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-300">
            <input
              type="checkbox"
              checked={localOnlyFilter}
              onChange={(e) => setLocalOnlyFilter(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-600 bg-hub-bg text-hub-accent"
            />
            <span>Только офлайн-совместимые (`supports_local_only`)</span>
          </label>
        </div>

        <div className="max-h-[44%] space-y-1.5 overflow-y-auto border-b border-hub-border p-2.5">
          {manifestsQuery.isLoading ? (
            <div className="py-6 text-center text-xs text-slate-400">
              Загрузка шаблонов пайплайнов...
            </div>
          ) : filteredManifests.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hub-border p-4 text-center text-xs text-slate-500">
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
                  className={`w-full rounded-xl border p-2.5 text-left transition ${
                    isSelected
                      ? "border-hub-accent bg-hub-accent/15 text-white"
                      : "border-hub-border/70 bg-hub-bg/70 text-slate-200 hover:border-slate-600 hover:bg-hub-elevated/60"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-semibold leading-snug">
                      {manifest.display_name}
                    </span>
                    <span
                      className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${
                        manifest.supports_local_only
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                          : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                      }`}
                    >
                      {manifest.supports_local_only ? "Локально" : "Гибрид"}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-[11px] text-slate-400">
                    {manifest.description}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-400">
                    <span className="rounded bg-slate-800/80 px-1.5 py-0.5 text-slate-300">
                      {CATEGORY_LABELS[manifest.category_id] ?? `Категория ${manifest.category_id}`}
                    </span>
                    <span className="rounded bg-slate-800/80 px-1.5 py-0.5 font-mono text-sky-300">
                      → {manifest.output_artifact_type}
                    </span>
                    <span>{manifest.stages.length} ст.</span>
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Run History */}
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center justify-between border-b border-hub-border px-3 py-2">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              История прогонов ({runs.length})
            </span>
          </div>
          <div className="flex-1 space-y-1.5 overflow-y-auto p-2.5">
            {runs.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hub-border p-4 text-center text-xs text-slate-500">
                Пока нет запусков. Выберите шаблон и нажмите «Запустить пайплайн».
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
                    className={`w-full rounded-lg border p-2 text-left transition ${
                      isSelected
                        ? "border-hub-accent bg-hub-elevated text-white"
                        : "border-hub-border/70 bg-hub-bg/60 text-slate-300 hover:border-slate-600"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[11px] font-medium text-slate-100">
                        {run.resolved_pipeline_id || run.pipeline_id}
                      </span>
                      <span
                        className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${meta.badgeClass}`}
                      >
                        {meta.label}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[10px] text-slate-400">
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
                    <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full transition-all ${
                          effectiveStatus === "COMPLETED"
                            ? "bg-emerald-500"
                            : effectiveStatus === "FAILED" ||
                                effectiveStatus === "QUALITY_GATE_FAILED"
                              ? "bg-rose-500"
                              : "bg-sky-500"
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
      <main className="min-w-0 flex-1 space-y-5 overflow-y-auto p-5">
        {actionFeedback && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs ${
              actionFeedback.kind === "ok"
                ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
                : "border-rose-500/40 bg-rose-950/30 text-rose-200"
            }`}
          >
            <span>{actionFeedback.text}</span>
            <button
              type="button"
              onClick={() => setActionFeedback(null)}
              className="text-slate-400 hover:text-white"
            >
              ✕
            </button>
          </div>
        )}

        {/* Top Grid: Launch Form (Left) & Live Stage Progress (Right) */}
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* Dynamic Form Card */}
          <section className="rounded-2xl border border-hub-border bg-hub-panel p-4 xl:col-span-6">
            {selectedManifest ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-hub-border pb-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Sparkles className="h-4 w-4 text-hub-accent" />
                      <h3 className="text-sm font-semibold text-white">
                        {selectedManifest.display_name}
                      </h3>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                          selectedManifest.supports_local_only
                            ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                            : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        supports_local_only: {String(selectedManifest.supports_local_only)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-400">
                      {selectedManifest.description}
                    </p>
                  </div>
                </div>

                {formError && (
                  <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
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
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={attachActiveProject}
                        onChange={(e) => setAttachActiveProject(e.target.checked)}
                        className="h-3.5 w-3.5 rounded border-slate-600 bg-hub-bg text-hub-accent"
                      />
                      <span>
                        Привязать к активному проекту:{" "}
                        <strong className="text-slate-100">{activeProject.name}</strong>
                      </span>
                    </label>
                  )}

                  <div className="flex items-center justify-between gap-3 pt-1">
                    <div className="text-[11px] text-slate-400">
                      Алиасы:{" "}
                      <span className="font-mono text-slate-300">
                        {selectedManifest.aliases.length > 0
                          ? selectedManifest.aliases.join(", ")
                          : selectedManifest.pipeline_id}
                      </span>
                    </div>
                    <button
                      type="submit"
                      disabled={runMutation.isPending}
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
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
              <div className="py-12 text-center text-xs text-slate-400">
                Выберите шаблон пайплайна из каталога слева.
              </div>
            )}
          </section>

          {/* Live Progress Card (Stage -> Transform -> Quality Gate -> Artifact Store) */}
          <section className="rounded-2xl border border-hub-border bg-hub-panel p-4 xl:col-span-6">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-hub-border pb-3">
              <div>
                <h3 className="text-sm font-semibold text-white">
                  Выполнение стадий (Stage → Transform → Quality Gate → Artifact Store)
                </h3>
                <p className="text-[11px] text-slate-400">
                  {selectedRun
                    ? `Прогон #${selectedRun.id.slice(0, 8)} · режим: ${String(
                        selectedRun.stage_outputs?.engine_mode ?? "mock_pipeline_runner",
                      )}`
                    : "Выберите или запустите пайплайн для отслеживания этапов"}
                </p>
              </div>

              {selectedRun && (
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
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
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-950/30 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50"
                    >
                      <Square className="h-3 w-3" />
                      <span>Отмена</span>
                    </button>
                  )}
                </div>
              )}
            </div>

            {selectedRun && (
              <div className="mb-3 space-y-2">
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full transition-all duration-300 ${
                      selectedRun.status === "COMPLETED"
                        ? "bg-emerald-500"
                        : selectedRun.status === "FAILED" ||
                            selectedRun.status === "QUALITY_GATE_FAILED"
                          ? "bg-rose-500"
                          : selectedRun.status === "AWAITING_HANDOFF"
                            ? "bg-amber-500"
                            : "bg-sky-500"
                    }`}
                    style={{
                      width: `${Math.min(100, Math.max(0, selectedRun.progress_pct))}%`,
                    }}
                  />
                </div>
                {selectedRun.error_message && (
                  <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
                    {selectedRun.error_message}
                  </div>
                )}
                {selectedRun.status === "AWAITING_HANDOFF" && (
                  <div className="rounded-lg border border-amber-500/40 bg-amber-950/25 px-3 py-2 text-xs text-amber-200">
                    Пайплайн ожидает подтверждения пользователя через браузерное
                    расширение (Контур D).
                    {selectedRunHandoffSessions.length > 0 && (
                      <div className="mt-1 space-y-1 text-[11px] text-amber-100/90">
                        {selectedRunHandoffSessions.map((hs) => {
                          const liveHs = handoffStatusUpdates[hs.id];
                          return (
                            <div key={hs.id} className="font-mono">
                              • Session {hs.id.slice(0, 8)} ({hs.target_site}):{" "}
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
                    className={`rounded-xl border px-3 py-2.5 text-xs transition ${
                      isFailed
                        ? "border-rose-500/40 bg-rose-950/20"
                        : isDone
                          ? "border-emerald-500/35 bg-emerald-950/15"
                          : isActive
                            ? "border-sky-500/45 bg-sky-950/25"
                            : "border-hub-border/70 bg-[#0b1019]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {isFailed ? (
                          <XCircle className="h-4 w-4 shrink-0 text-rose-400" />
                        ) : isDone ? (
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                        ) : isActive ? (
                          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-sky-400" />
                        ) : (
                          <Clock className="h-4 w-4 shrink-0 text-slate-500" />
                        )}
                        <span className="font-semibold text-slate-100">
                          {index + 1}. {stage.title}
                        </span>
                      </div>
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {stage.stage_type}
                      </span>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 pl-6 text-[10px]">
                      {stage.primary_target && (
                        <span className="inline-flex items-center gap-1 rounded bg-slate-800/80 px-1.5 py-0.5 font-mono text-slate-300">
                          <Cpu className="h-3 w-3 text-slate-400" />
                          {stage.primary_target}
                        </span>
                      )}
                      {stage.transform && stage.transform.engine !== "none" && (
                        <span className="inline-flex items-center gap-1 rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">
                          <Wrench className="h-3 w-3" />
                          Transform: {stage.transform.engine}
                        </span>
                      )}
                      {stage.quality_gate && (
                        <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-200">
                          <ShieldCheck className="h-3 w-3" />
                          Gate: {stage.quality_gate.gate_type} (≥
                          {stage.quality_gate.min_score})
                        </span>
                      )}
                      {stage.save_as_artifact && (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                          Artifact Store
                        </span>
                      )}
                    </div>

                    {stageMeta !== undefined && (
                      <div className="mt-1.5 pl-6 font-mono text-[10px] text-slate-400">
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
              <div className="mt-3 rounded-lg border border-hub-border bg-[#0b1019] p-2.5">
                <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  Live-события WebSocket ({runLiveEvents.length})
                </div>
                <div className="max-h-24 space-y-1 overflow-y-auto font-mono text-[10px] text-slate-300">
                  {runLiveEvents.map((ev, i) => (
                    <div key={`${ev.current_stage}-${i}`}>
                      [{ev.progress_pct ?? 0}%] {ev.status} · {ev.stage_title ?? ev.current_stage}
                      {ev.detail ? ` — ${ev.detail}` : ""}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        </div>

        {/* Artifact Gallery & Preview */}
        <section className="rounded-2xl border border-hub-border bg-hub-panel p-4">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-hub-border pb-3">
            <div>
              <h3 className="text-sm font-semibold text-white">
                Галерея артефактов ({filteredArtifacts.length} из {allArtifacts.length})
              </h3>
              <p className="text-[11px] text-slate-400">
                Безопасный предпросмотр через Bearer Blob-fetch, Pin/Unpin, скачивание и экспорт в Obsidian Vault.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-2 py-1">
                <Filter className="h-3.5 w-3.5 text-slate-400" />
                <select
                  value={artifactTypeFilter}
                  onChange={(e) =>
                    setArtifactTypeFilter(e.target.value as "all" | ArtifactType)
                  }
                  className="bg-transparent text-xs text-slate-200 focus:outline-none"
                >
                  {ARTIFACT_FILTER_OPTIONS.map((opt) => (
                    <option key={opt.id} value={opt.id} className="bg-hub-panel">
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-300 hover:border-slate-500">
                <input
                  type="checkbox"
                  checked={pinnedOnlyFilter}
                  onChange={(e) => setPinnedOnlyFilter(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-600 bg-hub-bg text-hub-accent"
                />
                <span>Pinned</span>
              </label>

              {selectedRun && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-300 hover:border-slate-500">
                  <input
                    type="checkbox"
                    checked={selectedRunArtifactsOnly}
                    onChange={(e) => setSelectedRunArtifactsOnly(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-600 bg-hub-bg text-hub-accent"
                  />
                  <span>Только #{selectedRun.id.slice(0, 8)}</span>
                </label>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            {/* Artifact List */}
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1 xl:col-span-5">
              {filteredArtifacts.length === 0 ? (
                <div className="rounded-xl border border-dashed border-hub-border p-8 text-center text-xs text-slate-500">
                  Нет артефактов под текущие фильтры. Запустите любой пайплайн (например, слайды, озвучку или транскрибацию).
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
                      className={`cursor-pointer rounded-xl border p-3 transition ${
                        isActive
                          ? "border-hub-accent bg-hub-accent/10"
                          : "border-hub-border/80 bg-[#0b1019] hover:border-slate-600"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          {artifactTypeIcon(art.artifact_type)}
                          <div className="min-w-0">
                            <div className="truncate text-xs font-semibold text-slate-100">
                              {art.filename || art.id}
                            </div>
                            <div className="text-[10px] text-slate-400">
                              {art.artifact_type} · {formatBytes(art.size_bytes)} ·{" "}
                              {new Date(art.created_at).toLocaleString("ru-RU")}
                            </div>
                          </div>
                        </div>
                        {art.pinned && (
                          <span className="shrink-0 rounded-full border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[9px] font-semibold text-amber-300">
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
                          className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-1 text-[11px] text-slate-200 hover:bg-hub-elevated"
                        >
                          <Eye className="h-3 w-3" />
                          <span>Превью</span>
                        </button>
                        <button
                          type="button"
                          disabled={pinMutation.isPending}
                          onClick={() =>
                            pinMutation.mutate({ id: art.id, pinned: !art.pinned })
                          }
                          className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] ${
                            art.pinned
                              ? "border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25"
                              : "border-hub-border bg-hub-bg text-slate-300 hover:bg-hub-elevated"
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
                          className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-1 text-[11px] text-slate-200 hover:bg-hub-elevated"
                        >
                          <Download className="h-3 w-3" />
                          <span>Скачать</span>
                        </button>
                        <button
                          type="button"
                          disabled={obsidianSaveMutation.isPending}
                          onClick={() => obsidianSaveMutation.mutate(art)}
                          className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-950/30 px-2 py-1 text-[11px] text-emerald-300 hover:bg-emerald-950/60"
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
            <div className="rounded-xl border border-hub-border bg-[#0f141e] p-3.5 xl:col-span-7">
              {selectedArtifact ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hub-border pb-2.5">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        {artifactTypeIcon(selectedArtifact.artifact_type)}
                        <h4 className="truncate text-xs font-semibold text-white">
                          {selectedArtifact.filename}
                        </h4>
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                        ID: {selectedArtifact.id} · SHA-256:{" "}
                        {selectedArtifact.sha256.slice(0, 14)}…
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleDownloadArtifact(selectedArtifact)}
                        className="inline-flex items-center gap-1 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1 text-[11px] text-slate-200 hover:bg-hub-elevated"
                      >
                        <Download className="h-3.5 w-3.5" />
                        <span>Скачать</span>
                      </button>
                      <button
                        type="button"
                        disabled={obsidianSaveMutation.isPending}
                        onClick={() => obsidianSaveMutation.mutate(selectedArtifact)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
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
                <div className="flex h-64 items-center justify-center text-xs text-slate-500">
                  Выберите артефакт слева для предпросмотра.
                </div>
              )}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
