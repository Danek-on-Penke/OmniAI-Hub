/** Interactive live PowerShell terminal powered by @xterm/xterm + @xterm/addon-fit over authenticated WS. */

import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { Eraser, RotateCw, Terminal as TerminalIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { HubApiClient } from "../../api/client";
import type { Project } from "../../types/api";

export interface ProjectInteractiveTerminalProps {
  apiClient: HubApiClient | null;
  project: Project | null;
  isVisible: boolean;
}

type TermConnStatus = "connecting" | "connected" | "closed" | "error";

interface TerminalWsServerMsg {
  type?: string;
  data?: string;
  backend?: string;
  shell?: string;
  cwd?: string;
  code?: number;
  message?: string;
}

const SMOKED_ESPRESSO_XTERM_THEME = {
  background: "rgba(0, 0, 0, 0)",
  foreground: "#F7EFE6",
  cursor: "#D9956E",
  cursorAccent: "#1D1410",
  selectionBackground: "rgba(217, 149, 110, 0.30)",
  selectionInactiveBackground: "rgba(217, 149, 110, 0.16)",
  black: "#261B16",
  red: "#E07A68",
  green: "#7BC48A",
  yellow: "#E5B567",
  blue: "#80A8D9",
  magenta: "#C899D6",
  cyan: "#78BFC2",
  white: "#EFE4D8",
  brightBlack: "#7E6758",
  brightRed: "#F29A88",
  brightGreen: "#9AD9A6",
  brightYellow: "#F2CA82",
  brightBlue: "#A3C2EA",
  brightMagenta: "#DDB7E8",
  brightCyan: "#9BD8DB",
  brightWhite: "#FFFAF4",
};

export function ProjectInteractiveTerminal({
  apiClient,
  project,
  isVisible,
}: ProjectInteractiveTerminalProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const fitAddonRef = useRef<FitAddon | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const [sessionEpoch, setSessionEpoch] = useState(0);
  const [connStatus, setConnStatus] = useState<TermConnStatus>("connecting");
  const [shellMeta, setShellMeta] = useState<{
    shell?: string;
    backend?: string;
  }>({});
  const [errorText, setErrorText] = useState<string | null>(null);

  const projectId = project?.id ?? null;
  const projectRootPath = project?.root_path ?? null;

  useEffect(() => {
    if (!apiClient || !projectId || !projectRootPath || !containerRef.current) {
      return;
    }

    const hostEl = containerRef.current;
    const term = new Terminal({
      cursorBlink: true,
      allowTransparency: true,
      convertEol: false,
      fontSize: 12,
      lineHeight: 1.35,
      fontFamily:
        '"Cascadia Mono", "Cascadia Code", Consolas, "Courier New", monospace',
      theme: SMOKED_ESPRESSO_XTERM_THEME,
      scrollback: 3000,
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(hostEl);

    terminalRef.current = term;
    fitAddonRef.current = fitAddon;

    let initialCols = 100;
    let initialRows = 26;
    if (hostEl.clientWidth > 0 && hostEl.clientHeight > 0) {
      try {
        fitAddon.fit();
        if (term.cols >= 20 && term.rows >= 5) {
          initialCols = term.cols;
          initialRows = term.rows;
        }
      } catch {
        // Ignore fit timing error before layout settles
      }
    }

    setConnStatus("connecting");
    setErrorText(null);
    setShellMeta({});

    const wsUrl = apiClient.getProjectTerminalWsUrl(
      projectId,
      initialCols,
      initialRows,
    );
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    const sendResize = () => {
      if (hostEl.clientWidth <= 0 || hostEl.clientHeight <= 0) {
        return;
      }
      try {
        fitAddon.fit();
      } catch {
        return;
      }
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(
          JSON.stringify({
            type: "resize",
            cols: term.cols,
            rows: term.rows,
          }),
        );
      }
    };

    ws.onopen = () => {
      setConnStatus("connected");
      window.requestAnimationFrame(sendResize);
    };

    ws.onmessage = (event) => {
      if (typeof event.data !== "string") return;
      try {
        const msg = JSON.parse(event.data) as TerminalWsServerMsg;
        if (msg.type === "output" && typeof msg.data === "string") {
          term.write(msg.data);
        } else if (msg.type === "ready") {
          setShellMeta({ shell: msg.shell, backend: msg.backend });
          setConnStatus("connected");
        } else if (msg.type === "exit") {
          term.write(
            `\r\n\x1b[38;2;217;149;110m[Процесс завершён с кодом ${msg.code ?? 0}]\x1b[0m\r\n`,
          );
          setConnStatus("closed");
        } else if (msg.type === "error") {
          setErrorText(msg.message ?? "Ошибка терминала");
          term.write(
            `\r\n\x1b[38;2;240;138;114m[${msg.message ?? "Ошибка терминала"}]\x1b[0m\r\n`,
          );
          setConnStatus("error");
        }
      } catch {
        term.write(event.data);
      }
    };

    ws.onerror = () => {
      setConnStatus("error");
      setErrorText("Не удалось подключиться к WebSocket терминала.");
    };

    ws.onclose = () => {
      setConnStatus((prev) => (prev === "error" ? prev : "closed"));
    };

    const dataDisposable = term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "input", data }));
      }
    });

    const resizeObserver = new ResizeObserver(() => {
      window.requestAnimationFrame(sendResize);
    });
    resizeObserver.observe(hostEl);

    return () => {
      resizeObserver.disconnect();
      dataDisposable.dispose();
      wsRef.current = null;
      if (
        ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING
      ) {
        ws.close();
      }
      term.dispose();
      terminalRef.current = null;
      fitAddonRef.current = null;
    };
  }, [apiClient, projectId, projectRootPath, sessionEpoch]);

  useEffect(() => {
    if (!isVisible) return;
    const timer = window.setTimeout(() => {
      const hostEl = containerRef.current;
      const fitAddon = fitAddonRef.current;
      const term = terminalRef.current;
      const ws = wsRef.current;
      if (
        !hostEl ||
        hostEl.clientWidth <= 0 ||
        hostEl.clientHeight <= 0 ||
        !fitAddon ||
        !term
      ) {
        return;
      }
      try {
        fitAddon.fit();
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(
            JSON.stringify({
              type: "resize",
              cols: term.cols,
              rows: term.rows,
            }),
          );
        }
      } catch {
        // Ignore hidden measurement error
      }
    }, 60);
    return () => window.clearTimeout(timer);
  }, [isVisible]);

  if (!project) {
    return (
      <div className="glass-terminal flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center text-xs text-[#EFE4D8]/75">
        <TerminalIcon className="mb-2 h-6 w-6 text-[#D9956E]" />
        Выберите или подключите локальный проект для запуска интерактивного
        PowerShell.
      </div>
    );
  }

  return (
    <div className="glass-terminal flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl">
      {/* Terminal Status Bar & Actions */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#D9956E]/20 bg-black/20 px-3 py-1.5 text-[11px]">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={`h-2 w-2 shrink-0 rounded-full ${
              connStatus === "connected"
                ? "bg-emerald-400"
                : connStatus === "connecting"
                  ? "animate-pulse bg-[#D9956E]"
                  : connStatus === "error"
                    ? "bg-rose-400"
                    : "bg-[#B8A898]"
            }`}
          />
          <span className="truncate font-mono text-[#F7EFE6]">
            {shellMeta.shell ?? "PowerShell"}
          </span>
          {shellMeta.backend && (
            <span className="rounded-full border border-[#D9956E]/35 bg-[#D9956E]/15 px-2 py-0.5 font-mono text-[9px] uppercase text-[#E6B08A]">
              {shellMeta.backend}
            </span>
          )}
          <span className="hidden truncate font-mono text-[10px] text-[#DFD2C5]/70 sm:inline">
            {project.root_path}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => terminalRef.current?.clear()}
            title="Очистить буфер терминала"
            className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/[0.06] px-2 py-1 text-[10px] font-medium text-[#EFE4D8] hover:bg-white/[0.14]"
          >
            <Eraser className="h-3 w-3 text-[#D9956E]" />
            <span>Очистить</span>
          </button>
          <button
            type="button"
            onClick={() => setSessionEpoch((prev) => prev + 1)}
            title="Перезапустить PowerShell-сессию"
            className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-[#D9956E]/35 bg-[#D9956E]/15 px-2 py-1 text-[10px] font-medium text-[#FFFAF4] hover:bg-[#D9956E]/25"
          >
            <RotateCw className="h-3 w-3 text-[#D9956E]" />
            <span>Перезапустить сессию</span>
          </button>
        </div>
      </div>

      {errorText && (
        <div className="shrink-0 border-b border-rose-500/30 bg-rose-950/50 px-3 py-1 text-[11px] text-rose-200">
          {errorText}
        </div>
      )}

      {/* XTerm Viewport Container */}
      <div
        ref={containerRef}
        onClick={() => terminalRef.current?.focus()}
        className="min-h-0 flex-1 overflow-hidden px-2 py-1.5"
      />
    </div>
  );
}
