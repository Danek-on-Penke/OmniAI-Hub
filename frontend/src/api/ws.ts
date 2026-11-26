/** Resilient WebSocket client for /api/v1/ws with seq tracking and exponential backoff. */

import type {
  PtyInputPayload,
  PtyResizePayload,
  WsEventEnvelope,
} from "../types/ws";

export type WsConnectionStatus =
  | "disconnected"
  | "connecting"
  | "connected"
  | "reconnecting";

const BACKOFF_STEPS_MS = [500, 1000, 2000, 5000] as const;

export interface HubWsCallbacks {
  onEvent: (event: WsEventEnvelope) => void;
  onStatusChange: (status: WsConnectionStatus) => void;
  onSeqUpdate?: (seq: number) => void;
}

export class HubWebSocketClient {
  private readonly wsUrl: string;
  private readonly token: string;
  private readonly callbacks: HubWsCallbacks;

  private socket: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private attempt = 0;
  private disposed = false;
  private lastSeq = 0;

  constructor(wsUrl: string, token: string, callbacks: HubWsCallbacks) {
    this.wsUrl = wsUrl;
    this.token = token;
    this.callbacks = callbacks;
  }

  connect(): void {
    if (this.disposed) return;
    this.clearReconnectTimer();
    this.callbacks.onStatusChange(
      this.attempt === 0 ? "connecting" : "reconnecting",
    );

    const url = `${this.wsUrl}?token=${encodeURIComponent(this.token)}`;
    const ws = new WebSocket(url);
    this.socket = ws;

    ws.onopen = () => {
      if (this.disposed) {
        ws.close(1000);
        return;
      }
      this.attempt = 0;
      this.callbacks.onStatusChange("connected");
    };

    ws.onmessage = (msgEvent: MessageEvent<string>) => {
      try {
        const parsed = JSON.parse(msgEvent.data) as WsEventEnvelope;
        if (typeof parsed.seq === "number" && parsed.seq > this.lastSeq) {
          this.lastSeq = parsed.seq;
          this.callbacks.onSeqUpdate?.(parsed.seq);
        }
        this.callbacks.onEvent(parsed);
      } catch {
        // Ignore malformed non-JSON frames safely
      }
    };

    ws.onerror = () => {
      // onclose handles reconnect cleanly
    };

    ws.onclose = () => {
      if (this.socket === ws) {
        this.socket = null;
      }
      if (this.disposed) {
        this.callbacks.onStatusChange("disconnected");
        return;
      }
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    this.clearReconnectTimer();
    const stepIndex = Math.min(this.attempt, BACKOFF_STEPS_MS.length - 1);
    const delayMs = BACKOFF_STEPS_MS[stepIndex];
    this.attempt += 1;
    this.callbacks.onStatusChange("reconnecting");
    this.reconnectTimer = window.setTimeout(() => {
      this.connect();
    }, delayMs);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  sendEvent(eventType: "pty.input" | "pty.resize", payload: PtyInputPayload | PtyResizePayload): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.socket.send(
      JSON.stringify({
        event_type: eventType,
        payload,
      }),
    );
    return true;
  }

  sendPtyInput(runId: string, dagTaskId: string, data: string): boolean {
    return this.sendEvent("pty.input", {
      run_id: runId,
      dag_task_id: dagTaskId,
      data,
    });
  }

  sendPtyResize(
    runId: string,
    dagTaskId: string,
    cols: number,
    rows: number,
  ): boolean {
    return this.sendEvent("pty.resize", {
      run_id: runId,
      dag_task_id: dagTaskId,
      cols,
      rows,
    });
  }

  disconnect(): void {
    this.disposed = true;
    this.clearReconnectTimer();
    if (this.socket) {
      this.socket.onclose = null;
      this.socket.close(1000);
      this.socket = null;
    }
    this.callbacks.onStatusChange("disconnected");
  }
}
