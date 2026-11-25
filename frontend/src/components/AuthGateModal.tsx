/** Fallback session authentication screen when running outside Vite dev middleware. */

import { KeyRound, RefreshCw } from "lucide-react";
import { useState, type FormEvent } from "react";
import {
  buildSessionCredentials,
  HubApiClient,
  saveManualSession,
  type SessionCredentials,
} from "../api/client";

interface AuthGateModalProps {
  errorMessage: string | null;
  onRetryAutoDev: () => Promise<void>;
  onAuthenticated: (creds: SessionCredentials) => void;
}

export function AuthGateModal({
  errorMessage,
  onRetryAutoDev,
  onAuthenticated,
}: AuthGateModalProps) {
  const [host, setHost] = useState("127.0.0.1");
  const [port, setPort] = useState("18470");
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(errorMessage);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanToken = token.trim();
    if (!cleanToken) return;
    setSubmitting(true);
    setLocalError(null);
    try {
      const creds = buildSessionCredentials(
        host,
        Number.parseInt(port, 10) || 18470,
        cleanToken,
        "manual",
      );
      const client = new HubApiClient(creds);
      await client.listProviders();
      saveManualSession(creds);
      onAuthenticated(creds);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? err.message
          : "Не удалось авторизоваться по указанному токену",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex h-full items-center justify-center bg-hub-bg p-4">
      <div className="w-full max-w-md rounded-2xl border border-hub-border bg-hub-panel p-6 shadow-2xl">
        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-hub-accent/20 text-hub-accent">
            <KeyRound className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-white">
              Подключение к OmniAI Hub Backend
            </h1>
            <p className="text-xs text-slate-400">
              Требуется per-boot Bearer-токен локального шлюза
            </p>
          </div>
        </div>

        {(localError || errorMessage) && (
          <div className="mb-4 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
            {localError ?? errorMessage}
          </div>
        )}

        {import.meta.env.DEV && (
          <button
            type="button"
            onClick={() => void onRetryAutoDev()}
            className="mb-4 flex w-full items-center justify-center gap-2 rounded-xl border border-hub-border bg-hub-elevated px-3 py-2 text-xs font-medium text-slate-200 transition hover:border-hub-accent"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Повторить авто-чтение dev-session.json</span>
          </button>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          <div className="grid grid-cols-3 gap-2">
            <div className="col-span-2">
              <label className="mb-1 block text-[11px] text-slate-400">
                Host
              </label>
              <input
                type="text"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-hub-accent"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">
                Port
              </label>
              <input
                type="number"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-hub-accent"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-slate-400">
              Per-Boot Bearer Token
            </label>
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Вставьте boot_session_token..."
              className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 outline-none focus:border-hub-accent"
            />
          </div>

          <button
            type="submit"
            disabled={!token.trim() || submitting}
            className="w-full rounded-xl bg-hub-accent py-2 text-xs font-semibold text-white transition hover:bg-hub-accentHover disabled:opacity-40"
          >
            {submitting ? "Подключение..." : "Подключиться"}
          </button>
        </form>
      </div>
    </div>
  );
}
