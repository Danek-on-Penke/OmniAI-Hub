/** Central chat area: realtime streaming, Markdown/code rendering, Stop button, and Routing Receipt metadata. */

import {
  AlertTriangle,
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  Send,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { ActiveStreamState } from "../store/useHubStore";
import type {
  ChatMessage,
  MessageUsage,
  RoutingReceipt,
} from "../types/api";
import type { SystemErrorPayload } from "../types/ws";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface ChatViewProps {
  conversationId: string | null;
  messages: ChatMessage[];
  activeStreams: Record<string, ActiveStreamState>;
  streamingMessageId: string | null;
  isSending: boolean;
  sendError: string | null;
  lastSystemError: SystemErrorPayload | null;
  onDismissErrors: () => void;
  onSendMessage: (prompt: string) => void;
  onStopGeneration: (messageId: string) => void;
  onEscalate: (receiptId: string, targetModelId?: string) => void;
  onOpenSettings: () => void;
}

function MessageMetadataFooter({
  receipt,
  usage,
  isStreaming,
  onEscalate,
}: {
  receipt: RoutingReceipt | null | undefined;
  usage: MessageUsage | null | undefined;
  isStreaming: boolean;
  onEscalate: (receiptId: string, targetModelId?: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);

  if (!receipt && !usage) return null;

  return (
    <div className="mt-2.5 border-t border-hub-border/70 pt-2 text-[11px] text-slate-400">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {receipt && (
            <button
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded bg-hub-bg px-2 py-0.5 font-mono text-[10px] text-slate-300 ring-1 ring-hub-border transition hover:text-white"
            >
              {expanded ? (
                <ChevronDown className="h-3 w-3" />
              ) : (
                <ChevronRight className="h-3 w-3" />
              )}
              <span>{receipt.model_id}</span>
              <span className="text-slate-500">·</span>
              <span className="text-sky-300">
                {receipt.proxy_policy_applied}
                {receipt.egress_country ? ` (${receipt.egress_country})` : ""}
              </span>
            </button>
          )}
          {usage && (
            <span className="font-mono text-[10px] text-slate-400">
              {usage.prompt_tokens}+{usage.completion_tokens} tok · $
              {usage.cost_usd.toFixed(5)} ({usage.cost_rub.toFixed(3)}₽) ·{" "}
              {usage.latency_ms} ms
            </span>
          )}
          {isStreaming && (
            <span className="inline-flex items-center gap-1 text-[10px] text-sky-400">
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-sky-400" />
              Поток...
            </span>
          )}
        </div>

        {receipt && receipt.escalation_targets.length > 0 && !isStreaming && (
          <button
            type="button"
            onClick={() =>
              onEscalate(receipt.id, receipt.escalation_targets[0])
            }
            title={`Эскалировать на ${receipt.escalation_targets[0]}`}
            className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-0.5 text-[10px] font-medium text-amber-300 transition hover:border-amber-500/50 hover:bg-amber-500/10"
          >
            <ArrowUpRight className="h-3 w-3" />
            <span>Эскалировать</span>
          </button>
        )}
      </div>

      {expanded && receipt && (
        <div className="mt-2 rounded-lg border border-hub-border/70 bg-hub-bg/80 p-2 text-[11px] text-slate-300">
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            <span>
              Блок: <strong className="text-white">{receipt.block_id}</strong>
            </span>
            <span>
              Категория:{" "}
              <strong className="text-white">
                #{receipt.category_id} ({receipt.category_slug})
              </strong>
            </span>
            <span>
              Сложность:{" "}
              <strong className="text-white">{receipt.complexity}/5</strong>
            </span>
            <span>
              Контур: <strong className="text-white">{receipt.contour}</strong>
            </span>
            <span>
              Уровень:{" "}
              <strong className="text-white">{receipt.cost_tier}</strong>
            </span>
          </div>
          <div className="mt-1 text-slate-400">{receipt.decision_reason}</div>
        </div>
      )}
    </div>
  );
}

const STARTER_PROMPTS = [
  "Напиши пример асинхронного FastAPI health-check с Pydantic v2",
  "[mock:slow] Покажи длинный пошаговый ответ для проверки кнопки Stop",
  "[mock:429] Симулируй Rate Limit 429 для проверки Circuit Breaker",
];

export function ChatView({
  conversationId,
  messages,
  activeStreams,
  streamingMessageId,
  isSending,
  sendError,
  lastSystemError,
  onDismissErrors,
  onSendMessage,
  onStopGeneration,
  onEscalate,
  onOpenSettings,
}: ChatViewProps) {
  const [input, setInput] = useState("");
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  // Combine persisted DB messages with live Zustand stream buffers.
  const renderedMessages: {
    id: string;
    role: ChatMessage["role"];
    content: string;
    reasoning: string;
    receipt: RoutingReceipt | null | undefined;
    usage: MessageUsage | null | undefined;
    isStreaming: boolean;
  }[] = messages.map((msg) => {
    const stream = activeStreams[msg.id];
    if (!stream) {
      return {
        id: msg.id,
        role: msg.role,
        content: msg.content,
        reasoning: "",
        receipt: msg.receipt,
        usage: msg.usage,
        isStreaming: false,
      };
    }
    return {
      id: msg.id,
      role: msg.role,
      content: stream.content || msg.content,
      reasoning: stream.reasoning,
      receipt: stream.receipt ?? msg.receipt,
      usage: stream.usage ?? msg.usage,
      isStreaming: stream.status === "streaming",
    };
  });

  // Also include any live stream for this conversation whose DB message hasn't loaded yet.
  if (conversationId) {
    for (const stream of Object.values(activeStreams)) {
      if (
        stream.conversationId === conversationId &&
        !renderedMessages.some((m) => m.id === stream.messageId)
      ) {
        renderedMessages.push({
          id: stream.messageId,
          role: "assistant",
          content: stream.content,
          reasoning: stream.reasoning,
          receipt: stream.receipt,
          usage: stream.usage,
          isStreaming: stream.status === "streaming",
        });
      }
    }
  }

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [renderedMessages.length, streamingMessageId, activeStreams]);

  const handleSubmit = () => {
    const trimmed = input.trim();
    if (!trimmed || isSending || Boolean(streamingMessageId)) return;
    setInput("");
    onSendMessage(trimmed);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-hub-bg">
      {/* Message feed */}
      <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-8">
        {renderedMessages.length === 0 ? (
          <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-hub-accent/15 text-hub-accent ring-1 ring-hub-accent/30">
              <Sparkles className="h-6 w-6" />
            </div>
            <h2 className="text-lg font-semibold text-slate-100">
              OmniAI Hub · Локальный шлюз
            </h2>
            <p className="mt-1.5 max-w-md text-xs leading-relaxed text-slate-400">
              Отправляйте запросы через встроенный{" "}
              <code className="rounded bg-slate-800 px-1 py-0.5 text-sky-300">
                mock
              </code>{" "}
              провайдер или подключите свои API-ключи и локальный Ollama в
              Настройках.
            </p>
            <div className="mt-5 grid w-full gap-2 sm:grid-cols-3">
              {STARTER_PROMPTS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => setInput(sample)}
                  className="rounded-xl border border-hub-border bg-hub-panel p-3 text-left text-xs text-slate-300 transition hover:border-hub-accent/60 hover:bg-hub-elevated hover:text-white"
                >
                  {sample}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-5">
            {renderedMessages.map((msg) => {
              const isUser = msg.role === "user";
              if (isUser) {
                return (
                  <div key={msg.id} className="flex justify-end">
                    <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-hub-accent px-4 py-2.5 text-sm leading-relaxed text-white shadow">
                      {msg.content}
                    </div>
                  </div>
                );
              }
              return (
                <div
                  key={msg.id}
                  className="rounded-2xl border border-hub-border bg-hub-panel px-4 py-3.5 shadow-sm"
                >
                  {msg.reasoning && (
                    <details className="mb-2.5 rounded-lg border border-hub-border/70 bg-hub-bg px-3 py-2 text-xs text-slate-400">
                      <summary className="cursor-pointer font-medium text-slate-300">
                        Рассуждения модели
                      </summary>
                      <div className="mt-2 whitespace-pre-wrap font-mono text-[11px]">
                        {msg.reasoning}
                      </div>
                    </details>
                  )}

                  {msg.content ? (
                    <MarkdownRenderer content={msg.content} />
                  ) : (
                    <div className="text-xs italic text-slate-500">
                      Ожидание первого токена...
                    </div>
                  )}

                  <MessageMetadataFooter
                    receipt={msg.receipt}
                    usage={msg.usage}
                    isStreaming={msg.isStreaming}
                    onEscalate={onEscalate}
                  />
                </div>
              );
            })}
            <div ref={scrollEndRef} />
          </div>
        )}
      </div>

      {/* Error banner (Route exhausted / upstream error) */}
      {(sendError || lastSystemError) && (
        <div className="mx-auto mb-2 w-full max-w-3xl px-4 sm:px-8">
          <div className="flex items-start justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/30 px-3.5 py-2.5 text-xs text-rose-200">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <div>
                <div className="font-semibold">
                  {lastSystemError?.error_code ?? "Ошибка маршрутизации"}
                </div>
                <div className="mt-0.5 text-rose-300/90">
                  {sendError ?? lastSystemError?.message}
                </div>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={onOpenSettings}
                className="rounded bg-rose-500/20 px-2 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/30"
              >
                Настройки
              </button>
              <button
                type="button"
                onClick={onDismissErrors}
                className="rounded p-1 text-rose-300 hover:bg-rose-500/20"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Composer */}
      <div className="border-t border-hub-border bg-hub-panel/70 px-4 py-3 sm:px-8">
        <div className="mx-auto flex max-w-3xl items-end gap-2.5">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            rows={2}
            placeholder="Введите запрос... (Enter — отправить, Shift+Enter — перенос строки)"
            className="max-h-44 min-h-[46px] flex-1 resize-y rounded-xl border border-hub-border bg-hub-bg px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 outline-none transition focus:border-hub-accent"
          />

          {streamingMessageId ? (
            <button
              type="button"
              onClick={() => onStopGeneration(streamingMessageId)}
              className="inline-flex h-[46px] shrink-0 items-center gap-1.5 rounded-xl bg-rose-600 px-4 text-xs font-semibold text-white transition hover:bg-rose-500"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="button"
              disabled={!input.trim() || isSending}
              onClick={handleSubmit}
              className="inline-flex h-[46px] shrink-0 items-center gap-1.5 rounded-xl bg-hub-accent px-4 text-xs font-semibold text-white transition hover:bg-hub-accentHover disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Отправить</span>
            </button>
          )}
        </div>
      </div>
    </main>
  );
}
