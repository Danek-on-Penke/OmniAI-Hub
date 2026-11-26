/** Chrome local storage helpers (never logs or exports client_secret). */

import type {
  HandoffSessionItem,
  HandoffTokenRecord,
  HealthResponse,
  PairingRecord,
} from "./types";

export const DEFAULT_GATEWAY_HOST = "127.0.0.1" as const;
export const DEFAULT_GATEWAY_PORT = 18470;

export interface StoredExtensionData {
  gatewayHost: "127.0.0.1" | "localhost";
  gatewayPort: number;
  pairing: PairingRecord | null;
  token: HandoffTokenRecord | null;
  sessions: HandoffSessionItem[];
  lastHealth: (HealthResponse & { checked_at: string }) | null;
  lastError: string | null;
  tabSessions: Record<string, string>; // sessionId -> String(tabId)
}

const STORAGE_KEYS = [
  "gatewayHost",
  "gatewayPort",
  "pairing",
  "token",
  "sessions",
  "lastHealth",
  "lastError",
  "tabSessions",
] as const;

export function normalizeGatewayHost(raw: string | undefined): "127.0.0.1" | "localhost" {
  return raw === "localhost" ? "localhost" : DEFAULT_GATEWAY_HOST;
}

export function normalizeGatewayPort(raw: unknown): number {
  const parsed = typeof raw === "number" ? raw : Number(raw);
  if (!Number.isInteger(parsed) || parsed < 1024 || parsed > 65535) {
    return DEFAULT_GATEWAY_PORT;
  }
  return parsed;
}

export async function loadStoredData(): Promise<StoredExtensionData> {
  const raw = await chrome.storage.local.get([...STORAGE_KEYS]);
  return {
    gatewayHost: normalizeGatewayHost(raw.gatewayHost as string | undefined),
    gatewayPort: normalizeGatewayPort(raw.gatewayPort),
    pairing: (raw.pairing as PairingRecord | null | undefined) ?? null,
    token: (raw.token as HandoffTokenRecord | null | undefined) ?? null,
    sessions: Array.isArray(raw.sessions) ? (raw.sessions as HandoffSessionItem[]) : [],
    lastHealth:
      (raw.lastHealth as (HealthResponse & { checked_at: string }) | null | undefined) ?? null,
    lastError: typeof raw.lastError === "string" ? raw.lastError : null,
    tabSessions:
      raw.tabSessions && typeof raw.tabSessions === "object"
        ? (raw.tabSessions as Record<string, string>)
        : {},
  };
}

export async function saveStoredPatch(patch: Partial<StoredExtensionData>): Promise<void> {
  await chrome.storage.local.set(patch as Record<string, unknown>);
}

export async function clearPairingStorage(): Promise<void> {
  await chrome.storage.local.set({
    pairing: null,
    token: null,
    sessions: [],
    tabSessions: {},
  });
}

export function isTokenFresh(token: HandoffTokenRecord | null): boolean {
  if (!token || !token.handoff_bearer_token) {
    return false;
  }
  const expMs = Date.parse(token.expires_at);
  if (Number.isNaN(expMs)) {
    return true;
  }
  // Refresh 60s before expiry
  return expMs - Date.now() > 60_000;
}
