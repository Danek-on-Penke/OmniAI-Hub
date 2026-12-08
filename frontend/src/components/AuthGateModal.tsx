/** Fallback session authentication & remote tunnel pairing screen. */

import { KeyRound, Laptop, RefreshCw } from "lucide-react";
import { useState, type FormEvent } from "react";
import {
  buildSessionCredentials,
  claimDevicePairing,
  HubApiClient,
  saveManualSession,
  type SessionCredentials,
} from "../api/client";
import { useHubStore } from "../store/useHubStore";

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
  const { addSavedNode, setActiveNodeId } = useHubStore();
  const [authMode, setAuthMode] = useState<"token" | "tunnel">("token");
  const [host, setHost] = useState("127.0.0.1");
  const [port, setPort] = useState("18470");
  const [token, setToken] = useState("");
  const [pairCode, setPairCode] = useState("");
  const [deviceName, setDeviceName] = useState("Ноутбук");
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(errorMessage);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setLocalError(null);
    const numPort = Number.parseInt(port, 10) || 18470;
    try {
      if (authMode === "tunnel") {
        const cleanCode = pairCode.trim();
        if (!cleanCode) return;
        const claimed = await claimDevicePairing({
          host,
          port: numPort,
          pairingCode: cleanCode,
          deviceName,
        });
        const nodeId = `remote:${claimed.device_id}`;
        const creds = buildSessionCredentials(
          host,
          numPort,
          claimed.device_token,
          "manual",
        );
        const probe = new HubApiClient(creds);
        await probe.listProviders();
        addSavedNode({
          id: nodeId,
          name: claimed.node_name || host.trim(),
          host: creds.host,
          port: numPort,
          token: claimed.device_token,
          isLocal: false,
          addedAt: claimed.created_at,
        });
        setActiveNodeId(nodeId);
        saveManualSession(creds);
        onAuthenticated(creds);
        return;
      }

      const cleanToken = token.trim();
      if (!cleanToken) return;
      const creds = buildSessionCredentials(host, numPort, cleanToken, "manual");
      const probe = new HubApiClient(creds);
      await probe.listProviders();
      setActiveNodeId("local");
      saveManualSession(creds);
      onAuthenticated(creds);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? err.message
          : "Не удалось авторизоваться на шлюзе",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="app-ambient-canvas flex h-full items-center justify-center p-4 text-hub-text">
      <div className="glass-island-strong w-full max-w-md rounded-2xl p-6">
        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-hub-border bg-hub-accentTint text-hub-accentText">
            {authMode === "tunnel" ? (
              <Laptop className="h-5 w-5" />
            ) : (
              <KeyRound className="h-5 w-5" />
            )}
          </div>
          <div>
            <h1 className="text-base font-semibold tracking-tight text-hub-text">
              Подключение к OmniAI Hub
            </h1>
            <p className="text-xs text-hub-textMuted">
              {authMode === "tunnel"
                ? "Сопряжение с домашним ПК через Tailscale / LAN по 6-значному коду"
                : "Введите временный Bearer-токен локального шлюза"}
            </p>
          </div>
        </div>

        <div className="glass-segmented mb-4 grid grid-cols-2 gap-1 rounded-xl p-1">
          <button
            type="button"
            onClick={() => {
              setAuthMode("token");
              setLocalError(null);
            }}
            className={`rounded-lg py-1.5 text-xs font-medium transition ${
              authMode === "token"
                ? "glass-segmented-tab-active text-hub-text"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            По токену
          </button>
          <button
            type="button"
            onClick={() => {
              setAuthMode("tunnel");
              setLocalError(null);
            }}
            className={`rounded-lg py-1.5 text-xs font-medium transition ${
              authMode === "tunnel"
                ? "glass-segmented-tab-active text-hub-text"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            Код туннеля (ПК)
          </button>
        </div>

        {(localError || errorMessage) && (
          <div className="mb-4 rounded-xl border border-hub-err/35 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
            {localError ?? errorMessage}
          </div>
        )}

        {authMode === "token" && import.meta.env.DEV && (
          <button
            type="button"
            onClick={() => void onRetryAutoDev()}
            className="mb-4 flex w-full items-center justify-center gap-2 rounded-xl border border-hub-border bg-hub-panel px-3 py-2 text-xs font-medium text-hub-text transition hover:bg-hub-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
          >
            <RefreshCw className="h-3.5 w-3.5 text-hub-textSecondary" />
            <span>Повторить чтение dev-session.json</span>
          </button>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          <div className="grid grid-cols-3 gap-2.5">
            <div className="col-span-2">
              <label
                htmlFor="auth-host"
                className="mb-1 block text-xs font-medium text-hub-textSecondary"
              >
                Адрес хоста
              </label>
              <input
                id="auth-host"
                type="text"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                placeholder={authMode === "tunnel" ? "100.x.y.z или 192.168.x.x" : "127.0.0.1"}
                className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 font-mono text-xs text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
              />
            </div>
            <div>
              <label
                htmlFor="auth-port"
                className="mb-1 block text-xs font-medium text-hub-textSecondary"
              >
                Порт
              </label>
              <input
                id="auth-port"
                type="number"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="tabular-nums w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 font-mono text-xs text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
              />
            </div>
          </div>

          {authMode === "token" ? (
            <div>
              <label
                htmlFor="auth-token"
                className="mb-1 block text-xs font-medium text-hub-textSecondary"
              >
                Токен сессии
              </label>
              <input
                id="auth-token"
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Вставьте boot_session_token..."
                className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 text-xs text-hub-text placeholder:text-hub-textMuted outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
              />
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label
                  htmlFor="auth-device-name"
                  className="mb-1 block text-xs font-medium text-hub-textSecondary"
                >
                  Имя устройства
                </label>
                <input
                  id="auth-device-name"
                  type="text"
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 text-xs text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
                />
              </div>
              <div>
                <label
                  htmlFor="auth-pair-code"
                  className="mb-1 block text-xs font-medium text-hub-textSecondary"
                >
                  6-значный код
                </label>
                <input
                  id="auth-pair-code"
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  value={pairCode}
                  onChange={(e) => setPairCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  placeholder="123456"
                  className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 font-mono text-xs tracking-widest text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
                />
              </div>
            </div>
          )}

          <button
            type="submit"
            disabled={
              submitting ||
              (authMode === "token"
                ? !token.trim()
                : pairCode.trim().length !== 6)
            }
            className="w-full rounded-xl bg-hub-accent py-2 text-xs font-semibold text-hub-accentFg transition hover:bg-hub-accentHover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 disabled:opacity-45"
          >
            {submitting
              ? "Подключение..."
              : authMode === "tunnel"
                ? "Подключиться к домашнему ПК"
                : "Подключиться"}
          </button>
        </form>
      </div>
    </div>
  );
}
