/** Localhost/127.0.0.1 HTTP REST client for OmniAI Hub Gateway. */

import { generateNonce, signHandoffTokenRequest } from "./crypto";
import type {
  HandoffClipRequest,
  HandoffClipResponse,
  HandoffSessionItem,
  HandoffTokenResponse,
  HealthResponse,
  PairingExchangeResponse,
  PairingRecord,
} from "./types";

export class GatewayHttpError extends Error {
  readonly status: number;
  readonly errorCode: string;

  constructor(status: number, message: string, errorCode = "GATEWAY_ERROR") {
    super(message);
    this.name = "GatewayHttpError";
    this.status = status;
    this.errorCode = errorCode;
  }
}

export function buildApiBaseUrl(host: "127.0.0.1" | "localhost", port: number): string {
  return `http://${host}:${port}/api/v1`;
}

export function buildHandoffWsUrl(
  host: "127.0.0.1" | "localhost",
  port: number,
  bearerToken: string,
): string {
  return `ws://${host}:${port}/api/v1/handoff/ws?token=${encodeURIComponent(bearerToken)}`;
}

async function parseErrorDetail(response: Response): Promise<{ code: string; message: string }> {
  try {
    const raw = (await response.json()) as Record<string, unknown>;
    const detail =
      raw.detail && typeof raw.detail === "object"
        ? (raw.detail as Record<string, unknown>)
        : raw;
    const code =
      typeof detail.error_code === "string" ? detail.error_code : `HTTP_${response.status}`;
    const message =
      typeof detail.message === "string"
        ? detail.message
        : typeof raw.detail === "string"
          ? raw.detail
          : `HTTP ${response.status}`;
    return { code, message };
  } catch {
    return { code: `HTTP_${response.status}`, message: `HTTP ${response.status}` };
  }
}

async function fetchJson<T>(
  url: string,
  options: RequestInit & { timeoutMs?: number } = {},
): Promise<T> {
  const { timeoutMs = 8000, headers, ...rest } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      ...rest,
      headers: {
        "Content-Type": "application/json",
        ...(headers as Record<string, string> | undefined),
      },
      signal: controller.signal,
    });
    if (!resp.ok) {
      const { code, message } = await parseErrorDetail(resp);
      throw new GatewayHttpError(resp.status, message, code);
    }
    if (resp.status === 204) {
      return undefined as T;
    }
    return (await resp.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export async function checkGatewayHealth(
  host: "127.0.0.1" | "localhost",
  port: number,
): Promise<HealthResponse> {
  return fetchJson<HealthResponse>(`${buildApiBaseUrl(host, port)}/health`, {
    method: "GET",
    timeoutMs: 3500,
  });
}

export async function exchangePairingCode(
  host: "127.0.0.1" | "localhost",
  port: number,
  pairingCode: string,
  clientName: string,
  clientSecret: string,
): Promise<PairingExchangeResponse> {
  return fetchJson<PairingExchangeResponse>(
    `${buildApiBaseUrl(host, port)}/auth/pairing/exchange`,
    {
      method: "POST",
      body: JSON.stringify({
        pairing_code: pairingCode.trim().toUpperCase(),
        client_name: clientName.trim() || "OmniAI Chrome Extension",
        client_secret: clientSecret,
      }),
    },
  );
}

export async function requestHandoffToken(
  host: "127.0.0.1" | "localhost",
  port: number,
  pairing: PairingRecord,
): Promise<HandoffTokenResponse> {
  const timestamp = Math.floor(Date.now() / 1000);
  const nonce = generateNonce();
  const signature_hmac = await signHandoffTokenRequest(
    pairing.client_secret,
    pairing.client_id,
    timestamp,
    nonce,
  );
  return fetchJson<HandoffTokenResponse>(
    `${buildApiBaseUrl(host, port)}/auth/handoff-token`,
    {
      method: "POST",
      body: JSON.stringify({
        client_id: pairing.client_id,
        timestamp,
        nonce,
        signature_hmac,
      }),
    },
  );
}

export async function listHandoffSessions(
  host: "127.0.0.1" | "localhost",
  port: number,
  bearerToken: string,
  limit = 30,
): Promise<HandoffSessionItem[]> {
  return fetchJson<HandoffSessionItem[]>(
    `${buildApiBaseUrl(host, port)}/handoff/sessions?limit=${limit}`,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${bearerToken}` },
    },
  );
}

export async function submitHandoffSessionResult(
  host: "127.0.0.1" | "localhost",
  port: number,
  bearerToken: string,
  sessionId: string,
  result: Record<string, unknown>,
  fallbackClipboard: boolean,
): Promise<HandoffSessionItem> {
  return fetchJson<HandoffSessionItem>(
    `${buildApiBaseUrl(host, port)}/handoff/sessions/${encodeURIComponent(sessionId)}/submit`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${bearerToken}` },
      body: JSON.stringify({
        result,
        fallback_clipboard: fallbackClipboard,
      }),
    },
  );
}

export async function cancelHandoffSession(
  host: "127.0.0.1" | "localhost",
  port: number,
  bearerToken: string,
  sessionId: string,
): Promise<HandoffSessionItem> {
  return fetchJson<HandoffSessionItem>(
    `${buildApiBaseUrl(host, port)}/handoff/sessions/${encodeURIComponent(sessionId)}/cancel`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${bearerToken}` },
    },
  );
}

export async function postHandoffClip(
  host: "127.0.0.1" | "localhost",
  port: number,
  bearerToken: string,
  request: HandoffClipRequest,
): Promise<HandoffClipResponse> {
  return fetchJson<HandoffClipResponse>(`${buildApiBaseUrl(host, port)}/handoff/clip`, {
    method: "POST",
    headers: { Authorization: `Bearer ${bearerToken}` },
    body: JSON.stringify(request),
    timeoutMs: 12000,
  });
}
