import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Database,
  FileCode,
  FolderGit2,
  FolderOpen,
  Loader2,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Save,
  Search,
  Server,
  ShieldAlert,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import type { HubApiClient } from "../api/client";
import type { MemoryTab } from "../store/useHubStore";
import type {
  ApprovalRequestItem,
  McpServerCreateRequest,
  McpServerStatus,
  McpToolCallResult,
  McpTransport,
  ObsidianEmbeddingMode,
  ObsidianNoteDetail,
  ObsidianSearchChunk,
  Project,
  SkillDetail,
} from "../types/api";
import type { ObsidianIndexProgressPayload } from "../types/ws";

interface MemorySkillsViewProps {
  apiClient: HubApiClient | null;
  activeTab: MemoryTab;
  onChangeTab: (tab: MemoryTab) => void;
  obsidianProgress: ObsidianIndexProgressPayload | null;
  pendingApprovalsCount: number;
  initialContextTarget?: string | null;
  onClearContextTarget?: () => void;
}

const TAB_ITEMS: { id: MemoryTab; label: string }[] = [
  { id: "obsidian", label: "Obsidian RAG" },
  { id: "skills", label: "Скиллы (.agents)" },
  { id: "projects", label: "Проекты и AGENTS.md" },
  { id: "mcp", label: "MCP и Approvals" },
];

function extractErrorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  return "Неизвестная ошибка запроса";
}

function CopyButton({ text, label = "Копировать" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1800);
        });
      }}
      className="inline-flex items-center gap-1 rounded border border-hub-border bg-hub-bg px-2 py-1 text-[11px] text-slate-300 transition hover:border-slate-500 hover:text-white"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-emerald-400" />
          <span className="text-emerald-300">Скопировано</span>
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" />
          <span>{label}</span>
        </>
      )}
    </button>
  );
}

// ============================================================================
// Tab 1: Obsidian RAG
// ============================================================================
function ObsidianTab({
  apiClient,
  obsidianProgress,
  initialNotePath,
  onClearInitialTarget,
}: {
  apiClient: HubApiClient;
  obsidianProgress: ObsidianIndexProgressPayload | null;
  initialNotePath?: string | null;
  onClearInitialTarget?: () => void;
}) {
  const queryClient = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["obsidian-status"],
    queryFn: () => apiClient.getObsidianStatus(),
  });

  const notesQuery = useQuery({
    queryKey: ["obsidian-notes"],
    queryFn: () => apiClient.listObsidianNotes(undefined, 50),
  });

  const [vaultPathInput, setVaultPathInput] = useState("");
  const [embeddingMode, setEmbeddingMode] =
    useState<ObsidianEmbeddingMode>("local_deterministic");
  const [autoReindex, setAutoReindex] = useState(true);
  const [configNotice, setConfigNotice] = useState<string | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"hybrid" | "fts" | "vec">(
    "hybrid",
  );
  const [searchTags, setSearchTags] = useState("");
  const [searchFolder, setSearchFolder] = useState("");
  const [searchResults, setSearchResults] = useState<
    ObsidianSearchChunk[] | null
  >(null);
  const [searchModeUsed, setSearchModeUsed] = useState<string | null>(null);

  const [openedNote, setOpenedNote] = useState<ObsidianNoteDetail | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);

  // Sync config inputs when status first loads
  useEffect(() => {
    const s = statusQuery.data;
    if (!s) return;
    setVaultPathInput((prev) => (prev === "" ? (s.vault_path ?? "") : prev));
    setEmbeddingMode(s.embedding_mode);
  }, [statusQuery.data]);

  const openNote = async (relPath: string) => {
    setNoteError(null);
    try {
      const detail = await apiClient.readObsidianNote(relPath);
      setOpenedNote(detail);
    } catch (err) {
      setNoteError(extractErrorMessage(err));
    }
  };

  useEffect(() => {
    if (!initialNotePath) return;
    void apiClient
      .readObsidianNote(initialNotePath)
      .then((detail) => {
        setOpenedNote(detail);
        setNoteError(null);
      })
      .catch((err) => {
        setNoteError(extractErrorMessage(err));
      })
      .finally(() => {
        onClearInitialTarget?.();
      });
  }, [apiClient, initialNotePath, onClearInitialTarget]);

  const saveConfigMutation = useMutation({
    mutationFn: () =>
      apiClient.updateObsidianConfig({
        vault_path: vaultPathInput.trim(),
        embedding_mode: embeddingMode,
        auto_reindex: autoReindex,
      }),
    onSuccess: (status) => {
      setConfigError(null);
      setConfigNotice(
        `Vault сохранён (${status.notes_count} заметок, ${status.chunks_count} чанков).`,
      );
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
    },
    onError: (err) => {
      setConfigNotice(null);
      setConfigError(extractErrorMessage(err));
    },
  });

  const reindexMutation = useMutation({
    mutationFn: (full: boolean) => apiClient.reindexObsidian(full),
    onSuccess: (res) => {
      setConfigError(null);
      setConfigNotice(
        `Переиндексация завершена: обновлено ${res.indexed_notes}, пропущено ${res.skipped_notes}, удалено ${res.deleted_notes}, всего чанков ${res.total_chunks}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
    },
    onError: (err) => {
      setConfigNotice(null);
      setConfigError(extractErrorMessage(err));
    },
  });

  const searchMutation = useMutation({
    mutationFn: () =>
      apiClient.searchObsidian({
        query: searchQuery.trim(),
        mode: searchMode,
        tags: searchTags
          .split(",")
          .map((t) => t.trim().replace(/^#/, ""))
          .filter(Boolean),
        folder: searchFolder.trim() || undefined,
        limit: 12,
      }),
    onSuccess: (res) => {
      setSearchResults(res.chunks);
      setSearchModeUsed(res.mode_used);
    },
    onError: (err) => {
      setConfigError(extractErrorMessage(err));
    },
  });

  const status = statusQuery.data;
  const syncState = obsidianProgress?.sync_status ?? status?.sync_status ?? "IDLE";

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Column: Config + Status + Notes List */}
      <div className="space-y-4 lg:col-span-5">
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Database className="h-4 w-4 text-amber-400" />
              <span>Obsidian Vault & Индексатор</span>
            </h3>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                syncState === "ERROR"
                  ? "bg-red-500/20 text-red-300"
                  : syncState === "SCANNING" || syncState === "EMBEDDING"
                    ? "bg-sky-500/20 text-sky-300"
                    : "bg-emerald-500/20 text-emerald-300"
              }`}
            >
              {syncState}
            </span>
          </div>

          <div className="mt-3 space-y-2.5 text-xs">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">
                Путь к Obsidian Vault
              </label>
              <input
                type="text"
                value={vaultPathInput}
                onChange={(e) => setVaultPathInput(e.target.value)}
                placeholder="C:\Users\...\ObsidianVault или f:\vault"
                className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 font-mono text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Режим эмбеддингов
                </label>
                <select
                  value={embeddingMode}
                  onChange={(e) =>
                    setEmbeddingMode(e.target.value as ObsidianEmbeddingMode)
                  }
                  className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                >
                  <option value="local_deterministic">
                    local_deterministic (офлайн)
                  </option>
                  <option value="ollama">ollama (локальный)</option>
                  <option value="fts_only">fts_only (только FTS5)</option>
                </select>
              </div>
              <div className="flex items-end pb-1">
                <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={autoReindex}
                    onChange={(e) => setAutoReindex(e.target.checked)}
                    className="rounded border-hub-border bg-hub-bg text-hub-accent"
                  />
                  <span>Автоиндексация при сохранении</span>
                </label>
              </div>
            </div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={!vaultPathInput.trim() || saveConfigMutation.isPending}
                onClick={() => saveConfigMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:opacity-50"
              >
                {saveConfigMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                <span>Сохранить Vault</span>
              </button>

              <button
                type="button"
                disabled={!status?.vault_configured || reindexMutation.isPending}
                onClick={() => reindexMutation.mutate(false)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 disabled:opacity-40"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${
                    reindexMutation.isPending ? "animate-spin" : ""
                  }`}
                />
                <span>Переиндексировать</span>
              </button>

              <button
                type="button"
                disabled={!status?.vault_configured || reindexMutation.isPending}
                onClick={() => reindexMutation.mutate(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 disabled:opacity-40"
              >
                <span>Полный сброс</span>
              </button>
            </div>
          </div>

          {/* Live Index Status Metrics */}
          {status && (
            <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-hub-border/70 bg-hub-bg p-2.5 text-[11px]">
              <div>
                <span className="text-slate-400">Заметок / Чанков: </span>
                <span className="font-semibold text-white">
                  {status.notes_count} / {status.chunks_count}
                </span>
              </div>
              <div>
                <span className="text-slate-400">Watcher: </span>
                <span
                  className={
                    status.watcher_active ? "text-emerald-300" : "text-slate-400"
                  }
                >
                  {status.watcher_active ? "активен" : "выключен"}
                </span>
              </div>
              <div>
                <span className="text-slate-400">sqlite-vec: </span>
                <span
                  className={
                    status.sqlite_vec_available
                      ? "text-emerald-300"
                      : "text-amber-300"
                  }
                >
                  {status.sqlite_vec_available
                    ? `ok (${status.embedding_dim}d)`
                    : "fallback"}
                </span>
              </div>
              <div className="truncate">
                <span className="text-slate-400">Индекс: </span>
                <span className="text-slate-200">
                  {status.last_indexed_at
                    ? new Date(status.last_indexed_at).toLocaleTimeString()
                    : "—"}
                </span>
              </div>
              {obsidianProgress &&
                obsidianProgress.total_notes > 0 &&
                (syncState === "SCANNING" || syncState === "EMBEDDING") && (
                  <div className="col-span-2 mt-1">
                    <div className="flex justify-between text-[10px] text-sky-300">
                      <span>
                        Прогресс: {obsidianProgress.indexed_notes}/
                        {obsidianProgress.total_notes}
                      </span>
                      {obsidianProgress.last_note_path && (
                        <span className="max-w-[180px] truncate">
                          {obsidianProgress.last_note_path}
                        </span>
                      )}
                    </div>
                  </div>
                )}
            </div>
          )}

          {configNotice && (
            <div className="mt-2.5 rounded-lg border border-emerald-500/30 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
              {configNotice}
            </div>
          )}
          {(configError || status?.last_error) && (
            <div className="mt-2.5 rounded-lg border border-red-500/30 bg-red-950/40 px-3 py-2 text-xs text-red-200">
              {configError ?? status?.last_error}
            </div>
          )}
        </section>

        {/* Indexed Notes Browser */}
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
              Индексированные заметки ({notesQuery.data?.length ?? 0})
            </h4>
          </div>
          <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
            {(notesQuery.data ?? []).map((note) => (
              <button
                key={note.id}
                type="button"
                onClick={() => void openNote(note.rel_path)}
                className={`w-full rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                  openedNote?.rel_path === note.rel_path
                    ? "border-hub-accent bg-hub-accent/15"
                    : "border-hub-border/70 bg-hub-bg hover:border-slate-500"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-slate-100">
                    {note.title || note.rel_path}
                  </span>
                  <span className="shrink-0 text-[10px] text-slate-500">
                    {note.word_count} сл.
                  </span>
                </div>
                <div className="mt-0.5 truncate font-mono text-[10px] text-slate-400">
                  {note.rel_path}
                </div>
                {note.tags.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {note.tags.slice(0, 4).map((tag) => (
                      <span
                        key={tag}
                        className="rounded bg-hub-elevated px-1.5 py-0.5 text-[10px] text-amber-300"
                      >
                        #{tag}
                      </span>
                    ))}
                  </div>
                )}
              </button>
            ))}
            {notesQuery.data?.length === 0 && (
              <div className="py-6 text-center text-xs text-slate-500">
                Заметки ещё не проиндексированы. Укажите Vault выше и нажмите
                «Сохранить Vault».
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Right Column: RAG Playground & Note Reader */}
      <div className="space-y-4 lg:col-span-7">
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
            <Search className="h-4 w-4 text-sky-400" />
            <span>RAG Playground (FTS5 + sqlite-vec + RRF)</span>
          </h3>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (searchQuery.trim()) searchMutation.mutate();
            }}
            className="mt-3 space-y-2.5"
          >
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Запрос к базе знаний (например: архитектура контуров, proxy geo, RAG)..."
                className="min-w-[220px] flex-1 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
              <select
                value={searchMode}
                onChange={(e) =>
                  setSearchMode(e.target.value as "hybrid" | "fts" | "vec")
                }
                className="rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
              >
                <option value="hybrid">hybrid (RRF)</option>
                <option value="fts">fts (BM25)</option>
                <option value="vec">vec (vector)</option>
              </select>
              <button
                type="submit"
                disabled={!searchQuery.trim() || searchMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:opacity-50"
              >
                {searchMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                <span>Поиск</span>
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                value={searchTags}
                onChange={(e) => setSearchTags(e.target.value)}
                placeholder="Фильтр тегов (через запятую)"
                className="rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1 text-[11px] text-slate-200 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
              <input
                type="text"
                value={searchFolder}
                onChange={(e) => setSearchFolder(e.target.value)}
                placeholder="Папка (например: Architecture)"
                className="rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1 text-[11px] text-slate-200 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
            </div>
          </form>

          {searchResults && (
            <div className="mt-4 space-y-2.5">
              <div className="flex items-center justify-between text-[11px] text-slate-400">
                <span>
                  Найдено фрагментов: {searchResults.length} (режим:{" "}
                  <code className="text-sky-300">{searchModeUsed}</code>)
                </span>
              </div>

              {searchResults.length === 0 ? (
                <div className="rounded-lg border border-hub-border/70 bg-hub-bg p-4 text-center text-xs text-slate-400">
                  Совпадений не найдено. Попробуйте другой запрос или режим
                  поиска.
                </div>
              ) : (
                <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                  {searchResults.map((chunk) => (
                    <div
                      key={chunk.chunk_id}
                      className="rounded-lg border border-hub-border bg-hub-bg p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => void openNote(chunk.rel_path)}
                          className="inline-flex items-center gap-1.5 font-medium text-amber-300 hover:underline"
                        >
                          <BookOpen className="h-3.5 w-3.5" />
                          <span>{chunk.citation}</span>
                        </button>
                        <div className="flex items-center gap-2 font-mono text-[10px] text-slate-400">
                          <span className="rounded bg-hub-elevated px-1.5 py-0.5 text-sky-300">
                            RRF {chunk.rrf_score.toFixed(4)}
                          </span>
                          {chunk.fts_rank != null && (
                            <span>FTS #{chunk.fts_rank}</span>
                          )}
                          {chunk.vec_rank != null && (
                            <span>Vec #{chunk.vec_rank}</span>
                          )}
                        </div>
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-slate-300">
                        {chunk.content}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Note Reader Panel */}
        {(openedNote || noteError) && (
          <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
            <div className="flex items-start justify-between gap-3 border-b border-hub-border pb-2.5">
              <div>
                <h4 className="text-sm font-semibold text-white">
                  {openedNote?.title ?? "Ошибка открытия заметки"}
                </h4>
                {openedNote && (
                  <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                    {openedNote.rel_path}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setOpenedNote(null);
                  setNoteError(null);
                }}
                className="rounded p-1 text-slate-400 hover:bg-hub-elevated hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {noteError ? (
              <div className="mt-3 text-xs text-red-300">{noteError}</div>
            ) : (
              openedNote && (
                <div className="mt-3 space-y-3">
                  {(openedNote.tags.length > 0 ||
                    openedNote.outgoing_links.length > 0) && (
                    <div className="flex flex-wrap gap-1.5 text-[11px]">
                      {openedNote.tags.map((tag) => (
                        <span
                          key={tag}
                          className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-200"
                        >
                          #{tag}
                        </span>
                      ))}
                      {openedNote.outgoing_links.map((link) => (
                        <span
                          key={link}
                          className="rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-200"
                        >
                          [[{link}]]
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="max-h-96 overflow-y-auto rounded-lg border border-hub-border bg-hub-bg p-3 prose prose-invert prose-sm max-w-none">
                    <ReactMarkdown>{openedNote.content}</ReactMarkdown>
                  </div>
                </div>
              )
            )}
          </section>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab 2: Skills (.agents/skills/)
// ============================================================================
function SkillsTab({
  apiClient,
  initialSkillName,
  onClearInitialTarget,
}: {
  apiClient: HubApiClient;
  initialSkillName?: string | null;
  onClearInitialTarget?: () => void;
}) {
  const queryClient = useQueryClient();
  const skillsQuery = useQuery({
    queryKey: ["skills"],
    queryFn: () => apiClient.listSkills(),
  });

  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [filterText, setFilterText] = useState("");
  const [editorContent, setEditorContent] = useState("");
  const [dirty, setDirty] = useState(false);
  const [skillMessage, setSkillMessage] = useState<string | null>(null);
  const [skillError, setSkillError] = useState<string | null>(null);

  const [selectedRefPath, setSelectedRefPath] = useState<string | null>(null);
  const [refContent, setRefContent] = useState<string | null>(null);

  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newTriggers, setNewTriggers] = useState("");
  const [newMarkdown, setNewMarkdown] = useState("");

  useEffect(() => {
    if (initialSkillName) {
      setSelectedName(initialSkillName);
      setCreating(false);
      onClearInitialTarget?.();
    } else if (!selectedName && skillsQuery.data && skillsQuery.data.length > 0) {
      setSelectedName(skillsQuery.data[0].name);
    }
  }, [initialSkillName, onClearInitialTarget, selectedName, skillsQuery.data]);

  const detailQuery = useQuery({
    queryKey: ["skill-detail", selectedName],
    queryFn: () => apiClient.getSkill(selectedName!),
    enabled: Boolean(selectedName),
  });

  useEffect(() => {
    if (detailQuery.data) {
      setEditorContent(detailQuery.data.markdown_content);
      setDirty(false);
      setSelectedRefPath(null);
      setRefContent(null);
    }
  }, [detailQuery.data]);

  const saveSkillMutation = useMutation({
    mutationFn: () => apiClient.putSkill(selectedName!, editorContent),
    onSuccess: (updated: SkillDetail) => {
      setDirty(false);
      setSkillError(null);
      setSkillMessage(`Скилл «${updated.header.name}» сохранён.`);
      void queryClient.invalidateQueries({ queryKey: ["skills"] });
      void queryClient.invalidateQueries({
        queryKey: ["skill-detail", selectedName],
      });
    },
    onError: (err) => {
      setSkillMessage(null);
      setSkillError(extractErrorMessage(err));
    },
  });

  const startCreateSkill = async () => {
    setCreating(true);
    setSkillError(null);
    setSkillMessage(null);
    setNewName("");
    setNewDesc("");
    setNewTriggers("");
    try {
      const tpl = await apiClient.getSkillTemplate();
      setNewMarkdown(tpl.markdown_content);
    } catch {
      setNewMarkdown(
        "---\nname: my-new-skill\ndescription: Описание скилла\nversion: 0.1.0\ntriggers:\n  - example\n---\n\n# Инструкции\n\nОпишите шаги выполнения.\n",
      );
    }
  };

  const createSkillMutation = useMutation({
    mutationFn: () =>
      apiClient.createSkill({
        name: newName.trim(),
        description: newDesc.trim(),
        triggers: newTriggers
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        markdown_content: newMarkdown.trim() ? newMarkdown : undefined,
      }),
    onSuccess: (created) => {
      setCreating(false);
      setSelectedName(created.header.name);
      setSkillError(null);
      setSkillMessage(`Создан новый скилл «${created.header.name}».`);
      void queryClient.invalidateQueries({ queryKey: ["skills"] });
    },
    onError: (err) => {
      setSkillMessage(null);
      setSkillError(extractErrorMessage(err));
    },
  });

  const openReference = async (relPath: string) => {
    if (!selectedName) return;
    setSelectedRefPath(relPath);
    try {
      const res = await apiClient.readSkillReference(selectedName, relPath);
      setRefContent(res.content);
    } catch (err) {
      setRefContent(`Ошибка загрузки файла: ${extractErrorMessage(err)}`);
    }
  };

  const filteredSkills = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    const list = skillsQuery.data ?? [];
    if (!q) return list;
    return list.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.triggers.some((t) => t.toLowerCase().includes(q)),
    );
  }, [filterText, skillsQuery.data]);

  const detail = detailQuery.data;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: Skills List */}
      <div className="space-y-3 lg:col-span-4">
        <div className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Sparkles className="h-4 w-4 text-violet-400" />
              <span>Скиллы ({skillsQuery.data?.length ?? 0})</span>
            </h3>
            <button
              type="button"
              onClick={() => void startCreateSkill()}
              className="inline-flex items-center gap-1 rounded-lg bg-hub-accent px-2.5 py-1 text-[11px] font-medium text-white hover:bg-hub-accentHover"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Новый</span>
            </button>
          </div>

          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Фильтр по имени или триггеру..."
            className="mt-3 w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
          />

          <div className="mt-3 max-h-[520px] space-y-1.5 overflow-y-auto pr-1">
            {filteredSkills.map((skill) => (
              <button
                key={skill.id}
                type="button"
                onClick={() => {
                  setCreating(false);
                  setSelectedName(skill.name);
                  setSkillMessage(null);
                  setSkillError(null);
                }}
                className={`w-full rounded-lg border px-3 py-2 text-left text-xs transition ${
                  !creating && selectedName === skill.name
                    ? "border-violet-500 bg-violet-500/15"
                    : "border-hub-border/70 bg-hub-bg hover:border-slate-500"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-semibold text-white">
                    {skill.name}
                  </span>
                  <span className="shrink-0 rounded bg-hub-elevated px-1.5 py-0.5 text-[10px] text-slate-300">
                    {skill.source}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] text-slate-400">
                  {skill.description}
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {skill.is_meta_skill && (
                    <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-200">
                      meta-skill
                    </span>
                  )}
                  {skill.has_references && (
                    <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] text-sky-300">
                      references
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Right: Editor or Create Form */}
      <div className="lg:col-span-8">
        {skillMessage && (
          <div className="mb-3 rounded-lg border border-emerald-500/30 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
            {skillMessage}
          </div>
        )}
        {skillError && (
          <div className="mb-3 rounded-lg border border-red-500/30 bg-red-950/40 px-3 py-2 text-xs text-red-200">
            {skillError}
          </div>
        )}

        {creating ? (
          <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
            <div className="flex items-center justify-between border-b border-hub-border pb-3">
              <h3 className="text-sm font-semibold text-white">
                Создание нового скилла из шаблона (`_template`)
              </h3>
              <button
                type="button"
                onClick={() => setCreating(false)}
                className="text-xs text-slate-400 hover:text-white"
              >
                Отмена
              </button>
            </div>

            <div className="mt-3 space-y-3 text-xs">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">
                    Имя скилла (slug, напр. `my-audit-skill`)
                  </label>
                  <input
                    type="text"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="code-audit-helper"
                    className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 font-mono text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">
                    Триггеры (через запятую)
                  </label>
                  <input
                    type="text"
                    value={newTriggers}
                    onChange={(e) => setNewTriggers(e.target.value)}
                    placeholder="audit, security, review"
                    className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Краткое описание (Header для Progressive Disclosure)
                </label>
                <input
                  type="text"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Автоматический аудит архитектуры и границ модулей"
                  className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Содержимое SKILL.md
                </label>
                <textarea
                  rows={14}
                  value={newMarkdown}
                  onChange={(e) => setNewMarkdown(e.target.value)}
                  className="w-full rounded-lg border border-hub-border bg-hub-bg p-3 font-mono text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                />
              </div>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  className="rounded-lg border border-hub-border px-3 py-1.5 text-xs text-slate-300 hover:text-white"
                >
                  Отмена
                </button>
                <button
                  type="button"
                  disabled={
                    !newName.trim() ||
                    !newDesc.trim() ||
                    createSkillMutation.isPending
                  }
                  onClick={() => createSkillMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-4 py-1.5 text-xs font-medium text-white hover:bg-hub-accentHover disabled:opacity-50"
                >
                  {createSkillMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Plus className="h-3.5 w-3.5" />
                  )}
                  <span>Создать скилл</span>
                </button>
              </div>
            </div>
          </section>
        ) : detail ? (
          <section className="space-y-4 rounded-xl border border-hub-border bg-hub-panel p-4">
            <div className="flex flex-wrap items-start justify-between gap-2 border-b border-hub-border pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-semibold text-white">
                    {detail.header.name}
                  </h3>
                  <span className="rounded bg-hub-elevated px-2 py-0.5 text-[10px] text-slate-300">
                    v{detail.header.version}
                  </span>
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  {detail.header.description}
                </p>
                <div className="mt-1.5 font-mono text-[10px] text-slate-500">
                  {detail.header.file_path}
                </div>
              </div>

              <button
                type="button"
                disabled={!dirty || saveSkillMutation.isPending}
                onClick={() => saveSkillMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:opacity-40"
              >
                {saveSkillMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                <span>{dirty ? "Сохранить SKILL.md*" : "Сохранено"}</span>
              </button>
            </div>

            {/* Progressive Disclosure Reference & Script Files (Level 3) */}
            {(detail.references.length > 0 || detail.scripts.length > 0) && (
              <div className="space-y-2 rounded-lg border border-hub-border/70 bg-hub-bg p-3">
                <div className="text-[11px] font-medium text-slate-300">
                  Ресурсы 3-го уровня (`references/` и `scripts/`, ленивая загрузка):
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {detail.references.map((refPath) => (
                    <button
                      key={refPath}
                      type="button"
                      onClick={() => void openReference(refPath)}
                      className={`rounded border px-2 py-1 text-[11px] transition ${
                        selectedRefPath === refPath
                          ? "border-sky-500 bg-sky-500/20 text-sky-200"
                          : "border-hub-border bg-hub-panel text-slate-300 hover:border-slate-500"
                      }`}
                    >
                      {refPath}
                    </button>
                  ))}
                  {detail.scripts.map((sc) => (
                    <span
                      key={sc}
                      className="rounded border border-hub-border/50 bg-hub-panel px-2 py-1 font-mono text-[11px] text-slate-400"
                    >
                      script: {sc}
                    </span>
                  ))}
                </div>

                {selectedRefPath && refContent !== null && (
                  <div className="mt-2 rounded-lg border border-hub-border bg-hub-panel p-3">
                    <div className="mb-2 flex items-center justify-between text-[11px] text-sky-300">
                      <span className="font-mono">{selectedRefPath}</span>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedRefPath(null);
                          setRefContent(null);
                        }}
                        className="text-slate-400 hover:text-white"
                      >
                        Скрыть
                      </button>
                    </div>
                    <pre className="max-h-60 overflow-auto whitespace-pre-wrap font-mono text-xs text-slate-200">
                      {refContent}
                    </pre>
                  </div>
                )}
              </div>
            )}

            <div>
              <label className="mb-1.5 block text-[11px] text-slate-400">
                Редактор `SKILL.md` (уровни 1 + 2: Frontmatter + Инструкции)
              </label>
              <textarea
                rows={18}
                value={editorContent}
                onChange={(e) => {
                  setEditorContent(e.target.value);
                  setDirty(true);
                }}
                className="w-full rounded-lg border border-hub-border bg-hub-bg p-3 font-mono text-xs leading-relaxed text-slate-100 focus:border-hub-accent focus:outline-none"
              />
            </div>
          </section>
        ) : (
          <div className="rounded-xl border border-hub-border bg-hub-panel p-8 text-center text-xs text-slate-400">
            Выберите скилл слева или создайте новый.
          </div>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab 3: Projects & AGENTS.md
// ============================================================================
function ProjectsTab({
  apiClient,
  initialFilePath,
  onClearInitialTarget,
}: {
  apiClient: HubApiClient;
  initialFilePath?: string | null;
  onClearInitialTarget?: () => void;
}) {
  const queryClient = useQueryClient();

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: () => apiClient.listProjects(),
  });

  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(
    null,
  );
  const [nameInput, setNameInput] = useState("");
  const [pathInput, setPathInput] = useState("");
  const [branchInput, setBranchInput] = useState("main");
  const [projectError, setProjectError] = useState<string | null>(null);
  const [projectNotice, setProjectNotice] = useState<string | null>(null);

  const [fileFilter, setFileFilter] = useState("");
  const [openedFilePath, setOpenedFilePath] = useState<string | null>(null);

  const projects = useMemo(() => projectsQuery.data ?? [], [projectsQuery.data]);
  const activeProject = projects.find((p) => p.is_active) ?? null;
  const effectiveProjectId =
    selectedProjectId ?? activeProject?.id ?? projects[0]?.id ?? null;

  useEffect(() => {
    if (initialFilePath && effectiveProjectId) {
      setOpenedFilePath(initialFilePath);
      onClearInitialTarget?.();
    }
  }, [effectiveProjectId, initialFilePath, onClearInitialTarget]);

  const agentsMdQuery = useQuery({
    queryKey: ["project-agents-md", effectiveProjectId],
    queryFn: () => apiClient.getProjectAgentsMd(effectiveProjectId!),
    enabled: Boolean(effectiveProjectId),
  });

  const filesQuery = useQuery({
    queryKey: ["project-files", effectiveProjectId, fileFilter],
    queryFn: () =>
      apiClient.listProjectFiles(effectiveProjectId!, fileFilter, 60),
    enabled: Boolean(effectiveProjectId),
  });

  const fileContentQuery = useQuery({
    queryKey: ["project-file-content", effectiveProjectId, openedFilePath],
    queryFn: () => apiClient.readProjectFile(effectiveProjectId!, openedFilePath!),
    enabled: Boolean(effectiveProjectId && openedFilePath),
  });

  const createProjectMutation = useMutation({
    mutationFn: () =>
      apiClient.createProject({
        name: nameInput.trim(),
        root_path: pathInput.trim(),
        default_branch: branchInput.trim() || "main",
      }),
    onSuccess: (created: Project) => {
      setNameInput("");
      setPathInput("");
      setSelectedProjectId(created.id);
      setProjectError(null);
      setProjectNotice(`Проект «${created.name}» зарегистрирован.`);
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setProjectNotice(null);
      setProjectError(extractErrorMessage(err));
    },
  });

  const activateMutation = useMutation({
    mutationFn: (id: string) => apiClient.activateProject(id),
    onSuccess: (proj) => {
      setSelectedProjectId(proj.id);
      setProjectError(null);
      setProjectNotice(`Проект «${proj.name}» активирован для чата и MCP.`);
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setProjectNotice(null);
      setProjectError(extractErrorMessage(err));
    },
  });

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: Register + List */}
      <div className="space-y-4 lg:col-span-5">
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
            <FolderGit2 className="h-4 w-4 text-sky-400" />
            <span>Добавить проект</span>
          </h3>
          <div className="mt-3 space-y-2 text-xs">
            <input
              type="text"
              value={nameInput}
              onChange={(e) => setNameInput(e.target.value)}
              placeholder="Название проекта (напр. OmniAI Hub)"
              className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
            />
            <input
              type="text"
              value={pathInput}
              onChange={(e) => setPathInput(e.target.value)}
              placeholder="Абсолютный путь (напр. f:\dev\omniai-hub)"
              className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 font-mono text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
            />
            <div className="flex gap-2">
              <input
                type="text"
                value={branchInput}
                onChange={(e) => setBranchInput(e.target.value)}
                placeholder="main"
                className="w-32 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 font-mono text-slate-100 focus:border-hub-accent focus:outline-none"
              />
              <button
                type="button"
                disabled={
                  !nameInput.trim() ||
                  !pathInput.trim() ||
                  createProjectMutation.isPending
                }
                onClick={() => createProjectMutation.mutate()}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 font-medium text-white hover:bg-hub-accentHover disabled:opacity-50"
              >
                {createProjectMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Plus className="h-3.5 w-3.5" />
                )}
                <span>Зарегистрировать</span>
              </button>
            </div>
          </div>

          {projectNotice && (
            <div className="mt-2.5 rounded-lg border border-emerald-500/30 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
              {projectNotice}
            </div>
          )}
          {projectError && (
            <div className="mt-2.5 rounded-lg border border-red-500/30 bg-red-950/40 px-3 py-2 text-xs text-red-200">
              {projectError}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <h4 className="mb-2.5 text-xs font-semibold uppercase tracking-wide text-slate-400">
            Проекты ({projects.length})
          </h4>
          <div className="space-y-2">
            {projects.map((proj) => {
              const selected = proj.id === effectiveProjectId;
              return (
                <div
                  key={proj.id}
                  onClick={() => {
                    setSelectedProjectId(proj.id);
                    setOpenedFilePath(null);
                  }}
                  className={`cursor-pointer rounded-lg border p-3 text-xs transition ${
                    selected
                      ? "border-hub-accent bg-hub-accent/10"
                      : "border-hub-border/70 bg-hub-bg hover:border-slate-500"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <FolderOpen className="h-3.5 w-3.5 text-sky-400" />
                      <span className="font-semibold text-white">
                        {proj.name}
                      </span>
                      {proj.is_active && (
                        <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          Активный
                        </span>
                      )}
                    </div>
                    {!proj.is_active && (
                      <button
                        type="button"
                        disabled={activateMutation.isPending}
                        onClick={(e) => {
                          e.stopPropagation();
                          activateMutation.mutate(proj.id);
                        }}
                        className="rounded border border-hub-border bg-hub-panel px-2 py-0.5 text-[11px] text-slate-200 hover:border-hub-accent hover:text-white"
                      >
                        Активировать
                      </button>
                    )}
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
                    {proj.root_path}
                  </div>
                </div>
              );
            })}
            {projects.length === 0 && (
              <div className="py-5 text-center text-xs text-slate-500">
                Нет зарегистрированных проектов. Добавьте папку репозитория
                выше.
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Right: AGENTS.md & Files Explorer */}
      <div className="space-y-4 lg:col-span-7">
        {effectiveProjectId ? (
          <>
            <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
              <div className="flex items-center justify-between gap-2 border-b border-hub-border pb-2.5">
                <h3 className="text-sm font-semibold text-white">
                  `AGENTS.md` проекта
                </h3>
                {agentsMdQuery.data?.sha256 && (
                  <span className="font-mono text-[10px] text-slate-400">
                    sha256: {agentsMdQuery.data.sha256.slice(0, 12)}…
                  </span>
                )}
              </div>

              {agentsMdQuery.isLoading ? (
                <div className="py-6 text-center text-xs text-slate-400">
                  Загрузка AGENTS.md...
                </div>
              ) : agentsMdQuery.data?.exists ? (
                <div className="mt-3 max-h-64 overflow-y-auto rounded-lg border border-hub-border bg-hub-bg p-3 prose prose-invert prose-sm max-w-none">
                  <ReactMarkdown>{agentsMdQuery.data.content}</ReactMarkdown>
                </div>
              ) : (
                <div className="mt-3 rounded-lg border border-hub-border/70 bg-hub-bg p-4 text-xs text-slate-400">
                  Файл `AGENTS.md` в корне этого проекта не найден.
                </div>
              )}
            </section>

            <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                  <FileCode className="h-4 w-4 text-emerald-400" />
                  <span>Файлы проекта (для `@file:` и MCP)</span>
                </h3>
                <input
                  type="text"
                  value={fileFilter}
                  onChange={(e) => setFileFilter(e.target.value)}
                  placeholder="Поиск пути файла..."
                  className="w-56 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1 text-xs text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
                />
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12">
                <div className="max-h-64 space-y-1 overflow-y-auto pr-1 md:col-span-5">
                  {(filesQuery.data ?? []).map((file) => (
                    <button
                      key={file.rel_path}
                      type="button"
                      onClick={() => setOpenedFilePath(file.rel_path)}
                      className={`flex w-full items-center justify-between gap-2 rounded border px-2 py-1.5 text-left text-[11px] transition ${
                        openedFilePath === file.rel_path
                          ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                          : "border-hub-border/60 bg-hub-bg text-slate-300 hover:border-slate-500"
                      }`}
                    >
                      <span className="truncate font-mono">
                        {file.rel_path}
                      </span>
                      <span className="shrink-0 text-[10px] text-slate-500">
                        {Math.max(1, Math.round(file.size_bytes / 1024))}K
                      </span>
                    </button>
                  ))}
                  {filesQuery.data?.length === 0 && (
                    <div className="py-4 text-center text-xs text-slate-500">
                      Файлы не найдены.
                    </div>
                  )}
                </div>

                <div className="md:col-span-7">
                  {openedFilePath && fileContentQuery.data ? (
                    <div className="rounded-lg border border-hub-border bg-hub-bg p-3">
                      <div className="mb-2 flex items-center justify-between text-[11px] text-slate-400">
                        <span className="truncate font-mono text-emerald-300">
                          {fileContentQuery.data.rel_path}
                        </span>
                        {fileContentQuery.data.truncated && (
                          <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                            truncated
                          </span>
                        )}
                      </div>
                      <pre className="max-h-56 overflow-auto font-mono text-[11px] leading-relaxed text-slate-200">
                        {fileContentQuery.data.content}
                      </pre>
                    </div>
                  ) : (
                    <div className="flex h-full min-h-[160px] items-center justify-center rounded-lg border border-hub-border/70 bg-hub-bg p-4 text-xs text-slate-500">
                      Выберите файл слева для предпросмотра через SafePathResolver.
                    </div>
                  )}
                </div>
              </div>
            </section>
          </>
        ) : (
          <div className="rounded-xl border border-hub-border bg-hub-panel p-8 text-center text-xs text-slate-400">
            Добавьте или выберите проект слева, чтобы увидеть `AGENTS.md` и
            список файлов.
          </div>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab 4: Bilateral MCP & HITL Approvals
// ============================================================================
function McpApprovalsTab({ apiClient }: { apiClient: HubApiClient }) {
  const queryClient = useQueryClient();

  const localMcpQuery = useQuery({
    queryKey: ["mcp-local"],
    queryFn: () => apiClient.getLocalMcpInfo(),
  });

  const serversQuery = useQuery({
    queryKey: ["mcp-servers"],
    queryFn: () => apiClient.listMcpServers(),
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals"],
    queryFn: () => apiClient.listApprovals(),
  });

  const [selectedSnippetKey, setSelectedSnippetKey] = useState<string>("");
  const [selectedServerId, setSelectedServerId] = useState<string | null>(null);
  const [selectedToolName, setSelectedToolName] = useState<string>("");
  const [toolArgsJson, setToolArgsJson] = useState("{}");
  const [approvalIdOverride, setApprovalIdOverride] = useState("");
  const [lastCallResult, setLastCallResult] = useState<McpToolCallResult | null>(
    null,
  );
  const [mcpError, setMcpError] = useState<string | null>(null);

  // Add Server form
  const [srvName, setSrvName] = useState("");
  const [srvTransport, setSrvTransport] = useState<McpTransport>("stdio");
  const [srvTarget, setSrvTarget] = useState("");
  const [srvArgs, setSrvArgs] = useState("");
  const [srvEnvRefs, setSrvEnvRefs] = useState("");
  const [srvMutating, setSrvMutating] = useState("");
  const [approvalNotes, setApprovalNotes] = useState<Record<string, string>>({});

  const snippets = useMemo(
    () => localMcpQuery.data?.client_snippets ?? {},
    [localMcpQuery.data],
  );
  const snippetKeys = useMemo(() => Object.keys(snippets), [snippets]);
  const activeSnippetKey =
    selectedSnippetKey && snippets[selectedSnippetKey]
      ? selectedSnippetKey
      : (snippetKeys[0] ?? "");

  const servers = useMemo(() => serversQuery.data ?? [], [serversQuery.data]);
  const clientServers = useMemo(
    () => servers.filter((s) => s.direction === "client"),
    [servers],
  );

  useEffect(() => {
    if (!selectedServerId && clientServers.length > 0) {
      setSelectedServerId(clientServers[0].id);
    }
  }, [clientServers, selectedServerId]);

  const toolsQuery = useQuery({
    queryKey: ["mcp-server-tools", selectedServerId],
    queryFn: () => apiClient.listMcpServerTools(selectedServerId!),
    enabled: Boolean(selectedServerId),
  });

  useEffect(() => {
    const tools = toolsQuery.data ?? [];
    if (tools.length > 0 && !tools.some((t) => t.name === selectedToolName)) {
      setSelectedToolName(tools[0].name);
    }
  }, [selectedToolName, toolsQuery.data]);

  const registerServerMutation = useMutation({
    mutationFn: () => {
      const envRefsObj: Record<string, string> = {};
      for (const line of srvEnvRefs.split("\n")) {
        const trimmed = line.trim();
        if (!trimmed || !trimmed.includes("=")) continue;
        const eqIdx = trimmed.indexOf("=");
        const k = trimmed.slice(0, eqIdx).trim();
        const v = trimmed.slice(eqIdx + 1).trim();
        if (k && v) envRefsObj[k] = v;
      }

      const payload: McpServerCreateRequest = {
        name: srvName.trim(),
        transport: srvTransport,
        command_or_url: srvTarget.trim(),
        args: srvArgs
          .split(/\s+/)
          .map((a) => a.trim())
          .filter(Boolean),
        env_refs: envRefsObj,
        mutating_tools: srvMutating
          .split(",")
          .map((m) => m.trim())
          .filter(Boolean),
      };
      return apiClient.registerMcpServer(payload);
    },
    onSuccess: (created: McpServerStatus) => {
      setMcpError(null);
      setSrvName("");
      setSrvTarget("");
      setSrvArgs("");
      setSrvEnvRefs("");
      setSrvMutating("");
      setSelectedServerId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      void queryClient.invalidateQueries({ queryKey: ["mcp-server-tools", created.id] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const reconnectMutation = useMutation({
    mutationFn: (serverId: string) => apiClient.reconnectMcpServer(serverId),
    onSuccess: (_, serverId) => {
      setMcpError(null);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      void queryClient.invalidateQueries({
        queryKey: ["mcp-server-tools", serverId],
      });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const deleteMutation = useMutation({
    mutationFn: (serverId: string) => apiClient.deleteMcpServer(serverId),
    onSuccess: (_, deletedId) => {
      setMcpError(null);
      if (selectedServerId === deletedId) setSelectedServerId(null);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const callToolMutation = useMutation({
    mutationFn: () => {
      let parsedArgs: Record<string, unknown> = {};
      if (toolArgsJson.trim()) {
        parsedArgs = JSON.parse(toolArgsJson) as Record<string, unknown>;
      }
      return apiClient.callMcpServerTool(selectedServerId!, {
        tool_name: selectedToolName,
        arguments: parsedArgs,
        approval_id: approvalIdOverride.trim() || undefined,
      });
    },
    onSuccess: (res) => {
      setMcpError(null);
      setLastCallResult(res);
      if (res.status === "APPROVAL_REQUIRED" && res.approval_id) {
        setApprovalIdOverride(res.approval_id);
        void queryClient.invalidateQueries({ queryKey: ["approvals"] });
      } else if (res.status === "COMPLETED") {
        setApprovalIdOverride("");
      }
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const resolveApprovalMutation = useMutation({
    mutationFn: ({
      id,
      decision,
      note,
    }: {
      id: string;
      decision: "APPROVED" | "REJECTED";
      note?: string;
    }) =>
      apiClient.resolveApproval(id, {
        decision,
        decision_note: note?.trim() || undefined,
      }),
    onSuccess: () => {
      setMcpError(null);
      void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const approvals = approvalsQuery.data ?? [];
  const pendingApprovals = approvals.filter((a) => a.status === "PENDING");
  const historyApprovals = approvals
    .filter((a) => a.status !== "PENDING")
    .slice(0, 6);

  return (
    <div className="space-y-4">
      {mcpError && (
        <div className="rounded-lg border border-red-500/30 bg-red-950/40 px-3 py-2 text-xs text-red-200">
          {mcpError}
        </div>
      )}

      {/* Top Grid: Local Hub MCP Server + HITL Approvals */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Local Hub MCP Server */}
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4 lg:col-span-6">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Server className="h-4 w-4 text-sky-400" />
              <span>Локальный MCP-сервер OmniAI Hub</span>
            </h3>
            <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
              read-only • active
            </span>
          </div>

          {localMcpQuery.data ? (
            <div className="mt-3 space-y-3 text-xs">
              <div className="space-y-1.5 rounded-lg border border-hub-border bg-hub-bg p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-400">
                    HTTP / Streamable-HTTP:
                  </span>
                  <CopyButton text={localMcpQuery.data.http_endpoint} />
                </div>
                <div className="font-mono text-[11px] text-sky-300">
                  {localMcpQuery.data.http_endpoint}
                </div>
                <div className="mt-1 border-t border-hub-border/50 pt-1.5 text-[11px] text-slate-400">
                  Stdio команда:{" "}
                  <code className="text-slate-200">
                    {localMcpQuery.data.stdio_command}{" "}
                    {localMcpQuery.data.stdio_args.join(" ")}
                  </code>
                </div>
              </div>

              <div>
                <div className="mb-1.5 text-[11px] text-slate-400">
                  Доступные инструменты ({localMcpQuery.data.tools.length}):
                </div>
                <div className="flex flex-wrap gap-1">
                  {localMcpQuery.data.tools.map((t) => (
                    <span
                      key={t.name}
                      title={t.description}
                      className="rounded border border-hub-border bg-hub-bg px-2 py-0.5 font-mono text-[10px] text-emerald-300"
                    >
                      {t.name}
                    </span>
                  ))}
                </div>
              </div>

              {snippetKeys.length > 0 && (
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <div className="flex flex-wrap gap-1">
                      {snippetKeys.map((key) => (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setSelectedSnippetKey(key)}
                          className={`rounded px-2 py-0.5 text-[11px] transition ${
                            activeSnippetKey === key
                              ? "bg-hub-accent text-white"
                              : "bg-hub-bg text-slate-300 hover:text-white"
                          }`}
                        >
                          {key}
                        </button>
                      ))}
                    </div>
                    {activeSnippetKey && (
                      <CopyButton text={snippets[activeSnippetKey]} />
                    )}
                  </div>
                  <pre className="max-h-36 overflow-auto rounded-lg border border-hub-border bg-hub-bg p-2.5 font-mono text-[11px] text-slate-200">
                    {snippets[activeSnippetKey]}
                  </pre>
                </div>
              )}
            </div>
          ) : (
            <div className="py-6 text-center text-xs text-slate-400">
              Загрузка параметров локального MCP...
            </div>
          )}
        </section>

        {/* HITL Approvals Queue */}
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4 lg:col-span-6">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              <span>Очередь HITL-подтверждений (Guardrails)</span>
            </h3>
            {pendingApprovals.length > 0 && (
              <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                Ожидает: {pendingApprovals.length}
              </span>
            )}
          </div>

          <div className="mt-3 max-h-80 space-y-2 overflow-y-auto pr-1">
            {pendingApprovals.map((item: ApprovalRequestItem) => (
              <div
                key={item.id}
                className="rounded-lg border border-amber-500/40 bg-amber-950/20 p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-amber-200">
                    {item.title}
                  </span>
                  <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-mono text-amber-300">
                    {item.approval_type}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-300">
                  {item.description}
                </p>
                <pre className="mt-2 max-h-24 overflow-auto rounded bg-hub-bg p-2 font-mono text-[10px] text-slate-300">
                  {JSON.stringify(item.payload, null, 2)}
                </pre>

                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={approvalNotes[item.id] ?? ""}
                    onChange={(e) =>
                      setApprovalNotes((prev) => ({
                        ...prev,
                        [item.id]: e.target.value,
                      }))
                    }
                    placeholder="Комментарий (опционально)"
                    className="min-w-[140px] flex-1 rounded border border-hub-border bg-hub-bg px-2 py-1 text-[11px] text-slate-200 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={resolveApprovalMutation.isPending}
                    onClick={() =>
                      resolveApprovalMutation.mutate({
                        id: item.id,
                        decision: "APPROVED",
                        note: approvalNotes[item.id],
                      })
                    }
                    className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>Approve</span>
                  </button>
                  <button
                    type="button"
                    disabled={resolveApprovalMutation.isPending}
                    onClick={() =>
                      resolveApprovalMutation.mutate({
                        id: item.id,
                        decision: "REJECTED",
                        note: approvalNotes[item.id],
                      })
                    }
                    className="inline-flex items-center gap-1 rounded bg-red-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-red-500 disabled:opacity-50"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    <span>Reject</span>
                  </button>
                </div>
              </div>
            ))}

            {pendingApprovals.length === 0 && (
              <div className="rounded-lg border border-hub-border/70 bg-hub-bg p-4 text-center text-xs text-slate-400">
                Ожидающих HITL-запросов нет. Mutating-инструменты внешних MCP
                появятся здесь перед выполнением.
              </div>
            )}

            {historyApprovals.length > 0 && (
              <div className="pt-2">
                <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Недавние решения
                </div>
                <div className="space-y-1">
                  {historyApprovals.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded border border-hub-border/60 bg-hub-bg px-2.5 py-1.5 text-[11px]"
                    >
                      <span className="truncate text-slate-300">
                        {item.title}
                      </span>
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          item.status === "APPROVED"
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-red-500/20 text-red-300"
                        }`}
                      >
                        {item.status}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Bottom Grid: External MCP Servers + Tool Runner */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* External MCP Servers Registration & List */}
        <section className="space-y-4 rounded-xl border border-hub-border bg-hub-panel p-4 lg:col-span-6">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
            <Plug className="h-4 w-4 text-emerald-400" />
            <span>Внешние MCP-серверы (Hub как клиент)</span>
          </h3>

          <div className="space-y-2 rounded-lg border border-hub-border bg-hub-bg p-3 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                value={srvName}
                onChange={(e) => setSrvName(e.target.value)}
                placeholder="Имя сервера (напр. demo-echo)"
                className="rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
              <select
                value={srvTransport}
                onChange={(e) =>
                  setSrvTransport(e.target.value as McpTransport)
                }
                className="rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 text-slate-100 focus:border-hub-accent focus:outline-none"
              >
                <option value="stdio">stdio</option>
                <option value="streamable_http">streamable_http</option>
                <option value="sse">sse</option>
              </select>
            </div>
            <input
              type="text"
              value={srvTarget}
              onChange={(e) => setSrvTarget(e.target.value)}
              placeholder={
                srvTransport === "stdio"
                  ? "Команда (напр. python или npx)"
                  : "URL эндпоинта (напр. http://127.0.0.1:9000/mcp)"
              }
              className="w-full rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 font-mono text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                type="text"
                value={srvArgs}
                onChange={(e) => setSrvArgs(e.target.value)}
                placeholder="Аргументы через пробел"
                className="rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 font-mono text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
              <input
                type="text"
                value={srvMutating}
                onChange={(e) => setSrvMutating(e.target.value)}
                placeholder="mutating tools (через запятую)"
                className="rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 font-mono text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
              />
            </div>
            <textarea
              rows={2}
              value={srvEnvRefs}
              onChange={(e) => setSrvEnvRefs(e.target.value)}
              placeholder="env_refs (по строке): API_TOKEN=keyring://omniai/mcp-demo"
              className="w-full rounded border border-hub-border bg-hub-panel px-2.5 py-1.5 font-mono text-[11px] text-slate-100 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
            />
            <button
              type="button"
              disabled={
                !srvName.trim() ||
                !srvTarget.trim() ||
                registerServerMutation.isPending
              }
              onClick={() => registerServerMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-hub-accentHover disabled:opacity-50"
            >
              {registerServerMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              <span>Подключить сервер</span>
            </button>
          </div>

          <div className="space-y-2">
            {servers.map((srv) => {
              const isLocal = srv.direction === "local_server";
              const isSelected = selectedServerId === srv.id;
              return (
                <div
                  key={srv.id}
                  className={`rounded-lg border p-3 text-xs transition ${
                    isSelected
                      ? "border-hub-accent bg-hub-accent/10"
                      : "border-hub-border/70 bg-hub-bg"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-white">
                        {srv.name}
                      </span>
                      <span className="rounded bg-hub-elevated px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {srv.transport}
                      </span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] ${
                          srv.health_status === "CONNECTED"
                            ? "bg-emerald-500/20 text-emerald-300"
                            : srv.health_status === "ERROR"
                              ? "bg-red-500/20 text-red-300"
                              : "bg-slate-700 text-slate-300"
                        }`}
                      >
                        {srv.health_status} ({srv.tools_count})
                      </span>
                    </div>

                    <div className="flex items-center gap-1">
                      {!isLocal && (
                        <>
                          <button
                            type="button"
                            onClick={() => setSelectedServerId(srv.id)}
                            className="rounded border border-hub-border bg-hub-panel px-2 py-0.5 text-[11px] text-slate-200 hover:border-hub-accent"
                          >
                            Инструменты
                          </button>
                          <button
                            type="button"
                            title="Переподключить"
                            disabled={reconnectMutation.isPending}
                            onClick={() => reconnectMutation.mutate(srv.id)}
                            className="rounded border border-hub-border bg-hub-panel p-1 text-slate-300 hover:text-white"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            title="Удалить сервер"
                            disabled={deleteMutation.isPending}
                            onClick={() => deleteMutation.mutate(srv.id)}
                            className="rounded border border-hub-border bg-hub-panel p-1 text-red-300 hover:bg-red-950/60"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
                    {srv.command_or_url} {srv.args.join(" ")}
                  </div>
                  {srv.last_error && (
                    <div className="mt-1 text-[11px] text-red-300">
                      {srv.last_error}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* Tool Discovery & Test Call Runner */}
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4 lg:col-span-6">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
            <Play className="h-4 w-4 text-sky-400" />
            <span>Тестовый вызов инструмента (через Guardrails)</span>
          </h3>

          {selectedServerId ? (
            <div className="mt-3 space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Инструмент выбранного сервера
                </label>
                <select
                  value={selectedToolName}
                  onChange={(e) => setSelectedToolName(e.target.value)}
                  className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 font-mono text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                >
                  {(toolsQuery.data ?? []).map((tool) => (
                    <option key={tool.name} value={tool.name}>
                      {tool.name}
                      {tool.is_mutating ? " [MUTATING -> HITL]" : " [READ]"}
                    </option>
                  ))}
                  {(toolsQuery.data ?? []).length === 0 && (
                    <option value="">Инструменты не обнаружены</option>
                  )}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Аргументы (JSON)
                </label>
                <textarea
                  rows={4}
                  value={toolArgsJson}
                  onChange={(e) => setToolArgsJson(e.target.value)}
                  className="w-full rounded-lg border border-hub-border bg-hub-bg p-2.5 font-mono text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={approvalIdOverride}
                  onChange={(e) => setApprovalIdOverride(e.target.value)}
                  placeholder="approval_id (подставляется при APPROVAL_REQUIRED)"
                  className="min-w-[200px] flex-1 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 font-mono text-[11px] text-slate-200 placeholder-slate-500 focus:border-hub-accent focus:outline-none"
                />
                <button
                  type="button"
                  disabled={!selectedToolName || callToolMutation.isPending}
                  onClick={() => callToolMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3.5 py-1.5 text-xs font-medium text-white hover:bg-hub-accentHover disabled:opacity-50"
                >
                  {callToolMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  <span>Вызвать</span>
                </button>
              </div>

              {lastCallResult && (
                <div className="rounded-lg border border-hub-border bg-hub-bg p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="font-semibold text-white">
                      Статус:{" "}
                      <span
                        className={
                          lastCallResult.status === "COMPLETED"
                            ? "text-emerald-300"
                            : lastCallResult.status === "APPROVAL_REQUIRED"
                              ? "text-amber-300"
                              : "text-red-300"
                        }
                      >
                        {lastCallResult.status}
                      </span>
                    </span>
                    <span className="font-mono text-slate-400">
                      guardrail: {lastCallResult.guardrail_decision}
                    </span>
                  </div>

                  {lastCallResult.status === "APPROVAL_REQUIRED" && (
                    <div className="mt-2 flex items-start gap-2 rounded border border-amber-500/30 bg-amber-950/30 p-2 text-[11px] text-amber-200">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                      <span>
                        Вызов ожидает подтверждения HITL. Нажмите{" "}
                        <strong>Approve</strong> в очереди выше, затем нажмите{" "}
                        <strong>Вызвать</strong> повторно (approval_id уже
                        подставлен).
                      </span>
                    </div>
                  )}

                  <pre className="mt-2 max-h-48 overflow-auto font-mono text-[11px] text-slate-200">
                    {JSON.stringify(lastCallResult.content, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          ) : (
            <div className="mt-4 rounded-lg border border-hub-border/70 bg-hub-bg p-6 text-center text-xs text-slate-400">
              Подключите или выберите внешний MCP-сервер слева, чтобы просмотреть
              его инструменты и выполнить вызов через Guardrails.
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

// ============================================================================
// Main Screen Component
// ============================================================================
export function MemorySkillsView({
  apiClient,
  activeTab,
  onChangeTab,
  obsidianProgress,
  pendingApprovalsCount,
  initialContextTarget,
  onClearContextTarget,
}: MemorySkillsViewProps) {
  if (!apiClient) {
    return (
      <div className="flex flex-1 items-center justify-center bg-hub-bg text-xs text-slate-400">
        Подключение к шлюзу OmniAI Hub...
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-hub-bg">
      {/* Screen Sub-Header & Tabs */}
      <div className="border-b border-hub-border bg-hub-panel/70 px-6 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">
              Единая память, Скиллы и MCP
            </h2>
            <p className="text-xs text-slate-400">
              Локальный Obsidian RAG (FTS5 + sqlite-vec), `.agents/skills/`,
              контекст проектов и двусторонний MCP с HITL-подтверждениями.
            </p>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap gap-1">
          {TAB_ITEMS.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onChangeTab(tab.id)}
                className={`inline-flex items-center gap-2 border-b-2 px-3.5 py-2 text-xs font-medium transition ${
                  active
                    ? "border-hub-accent text-white"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                <span>{tab.label}</span>
                {tab.id === "mcp" && pendingApprovalsCount > 0 && (
                  <span className="rounded-full bg-amber-500/25 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Tab Body */}
      <div className="flex-1 overflow-y-auto p-6">
        {activeTab === "obsidian" && (
          <ObsidianTab
            apiClient={apiClient}
            obsidianProgress={obsidianProgress}
            initialNotePath={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
          />
        )}
        {activeTab === "skills" && (
          <SkillsTab
            apiClient={apiClient}
            initialSkillName={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
          />
        )}
        {activeTab === "projects" && (
          <ProjectsTab
            apiClient={apiClient}
            initialFilePath={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
          />
        )}
        {activeTab === "mcp" && <McpApprovalsTab apiClient={apiClient} />}
      </div>
    </div>
  );
}
