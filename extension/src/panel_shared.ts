/** Shared UI controller for popup.html and sidepanel.html (safe DOM rendering, zero external deps). */

import type {
  ExtensionStateSnapshot,
  HandoffClipAction,
  HandoffClipResponse,
  HandoffSessionItem,
  RuntimeRequestMessage,
} from "./types";

const PIPELINE_CHOICES: Array<{ id: string; label: string }> = [
  { id: "slides_deck", label: "Слайды и презентация (slides_deck)" },
  { id: "deep_research_obsidian", label: "Deep Research -> Obsidian" },
  { id: "author_style_text", label: "Текст в стиле автора" },
  { id: "tts_voiceover", label: "Озвучка текста (tts_voiceover)" },
  { id: "media_storyboard", label: "Раскадровка (media_storyboard)" },
  { id: "music_audio_studio", label: "Музыка / SFX (music_audio_studio)" },
];

async function sendRuntime<T = { ok: boolean; state?: ExtensionStateSnapshot; error?: string }>(
  msg: RuntimeRequestMessage,
): Promise<T> {
  return (await chrome.runtime.sendMessage(msg)) as T;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

export function mountExtensionPanel(mode: "popup" | "sidepanel"): void {
  const root = document.getElementById("app");
  if (!root) {
    return;
  }
  const container: HTMLElement = root;

  let currentState: ExtensionStateSnapshot | null = null;
  let notice: { kind: "ok" | "error" | "info"; text: string } | null = null;
  let busy = false;
  let selectedPipelineId = "slides_deck";

  const showNotice = (kind: "ok" | "error" | "info", text: string) => {
    notice = { kind, text };
    render();
  };

  async function refreshState(reconnect = false): Promise<void> {
    const res = await sendRuntime<{
      ok: boolean;
      state?: ExtensionStateSnapshot;
      error?: string;
    }>({ type: reconnect ? "RECONNECT_WS" : "GET_STATE" });
    if (res?.state) {
      currentState = res.state;
    }
    if (!res?.ok && res?.error) {
      notice = { kind: "error", text: res.error };
    }
    render();
  }

  async function runAction(fn: () => Promise<void>): Promise<void> {
    if (busy) {
      return;
    }
    busy = true;
    render();
    try {
      await fn();
    } catch (err) {
      notice = {
        kind: "error",
        text: err instanceof Error ? err.message : "Ошибка операции",
      };
    } finally {
      busy = false;
      render();
    }
  }

  async function triggerClip(
    action: HandoffClipAction,
    includeObsidianMention = false,
  ): Promise<void> {
    await runAction(async () => {
      const res = await sendRuntime<{
        ok: boolean;
        result?: HandoffClipResponse;
        error?: string;
      }>({
        type: "CLIP_ACTIVE_TAB",
        includeObsidianMention,
        request: {
          action,
          pipeline_id: action === "run_pipeline" ? selectedPipelineId : undefined,
        },
      });
      if (!res?.ok || !res.result) {
        showNotice("error", res?.error || "Не удалось выполнить действие с текущей вкладкой.");
        return;
      }
      const r = res.result;
      const suffix = r.obsidian_rel_path
        ? ` (${r.obsidian_rel_path})`
        : r.pipeline_run_id
          ? ` (run: ${r.pipeline_run_id.slice(0, 8)})`
          : r.conversation_id
            ? ` (chat: ${r.conversation_id.slice(0, 8)})`
            : "";
      showNotice("ok", `${r.detail}${suffix}`);
      const refreshed = await sendRuntime<{ ok: boolean; state?: ExtensionStateSnapshot }>({
        type: "GET_STATE",
      });
      if (refreshed?.state) {
        currentState = refreshed.state;
      }
    });
  }

  function renderSessionCard(session: HandoffSessionItem): HTMLElement {
    const item = el("div", "session-item");

    const top = el("div", "session-top");
    const siteBadge = el("span", "badge badge-site", session.target_site);
    const statusBadge = el(
      "span",
      `badge ${
        session.status === "COMPLETED"
          ? "badge-ok"
          : session.status === "FAILED" || session.status === "CANCELLED" || session.status === "EXPIRED"
            ? "badge-err"
            : "badge-warn"
      }`,
      session.status,
    );
    top.append(siteBadge, statusBadge);

    const meta = el(
      "div",
      "session-meta",
      `ID: ${session.id.slice(0, 10)} · ${session.target_url}`,
    );

    item.append(top, meta);

    const isActive = ["CREATED", "DISPATCHED", "INJECTED", "AWAITING_USER_ACTION"].includes(
      session.status,
    );
    if (isActive) {
      const btnRow = el("div", "session-actions");

      const openBtn = el("button", "btn btn-sm", "Открыть");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => {
        void chrome.tabs.create({ url: session.target_url, active: true });
      });

      const capBtn = el("button", "btn btn-sm btn-emerald", "Захватить");
      capBtn.type = "button";
      capBtn.disabled = busy;
      capBtn.addEventListener("click", () => {
        void runAction(async () => {
          const res = await sendRuntime<{ ok: boolean; error?: string }>({
            type: "CAPTURE_FROM_ACTIVE_TAB",
            sessionId: session.id,
          });
          if (!res?.ok) {
            showNotice("error", res?.error || "Не удалось захватить результат со вкладки.");
          } else {
            showNotice("ok", "Запрос захвата отправлен на активную вкладку.");
            await refreshState(false);
          }
        });
      });

      const cancelBtn = el("button", "btn btn-sm btn-danger", "Отмена");
      cancelBtn.type = "button";
      cancelBtn.disabled = busy;
      cancelBtn.addEventListener("click", () => {
        void runAction(async () => {
          const res = await sendRuntime<{ ok: boolean; error?: string }>({
            type: "CANCEL_SESSION",
            sessionId: session.id,
          });
          if (!res?.ok) {
            showNotice("error", res?.error || "Не удалось отменить сессию.");
          } else {
            showNotice("info", "Сессия отменена.");
            await refreshState(false);
          }
        });
      });

      btnRow.append(openBtn, capBtn, cancelBtn);
      item.append(btnRow);
    }

    return item;
  }

  function render(): void {
    container.innerHTML = "";
    const st = currentState;

    const shell = el("div", `panel-shell ${mode === "sidepanel" ? "mode-side" : "mode-popup"}`);

    // Header
    const header = el("header", "panel-header");
    const brand = el("div", "brand-col");
    brand.append(
      el("div", "brand-title", "OmniAI Hub · Контур D"),
      el("div", "brand-sub", mode === "sidepanel" ? "Side Panel" : "Browser Companion"),
    );

    const headerActions = el("div", "header-actions");
    const refreshBtn = el("button", "btn btn-sm", "Обновить");
    refreshBtn.type = "button";
    refreshBtn.disabled = busy;
    refreshBtn.addEventListener("click", () => {
      void runAction(async () => {
        await sendRuntime({ type: "PING_GATEWAY" });
        await refreshState(true);
      });
    });
    headerActions.append(refreshBtn);

    if (mode === "popup") {
      const sideBtn = el("button", "btn btn-sm", "Боковая панель");
      sideBtn.type = "button";
      sideBtn.addEventListener("click", () => {
        void sendRuntime({ type: "OPEN_SIDEPANEL" }).then(() => window.close());
      });
      headerActions.append(sideBtn);
    }

    header.append(brand, headerActions);
    shell.append(header);

    // Status Pills
    const statusRow = el("div", "status-bar");
    const gwOk = Boolean(st?.health && st.health.status === "ok");
    const gwPill = el(
      "span",
      `pill ${gwOk ? "pill-ok" : "pill-err"}`,
      gwOk ? `Шлюз OK (${st?.health?.version ?? "dev"})` : "Шлюз недоступен",
    );
    const wsPill = el(
      "span",
      `pill ${st?.wsConnected ? "pill-ok" : st?.pairing.paired ? "pill-warn" : "pill-muted"}`,
      st?.wsConnected
        ? "WS подключён"
        : st?.pairing.paired
          ? "WS переподключение..."
          : "Не сопряжён",
    );
    statusRow.append(gwPill, wsPill);
    shell.append(statusRow);

    if (notice || st?.lastError) {
      const bannerText = notice?.text || st?.lastError || "";
      const bannerKind = notice?.kind || "error";
      const banner = el("div", `notice notice-${bannerKind}`, bannerText);
      shell.append(banner);
    }

    // Port Config Section
    const portSec = el("section", "card");
    portSec.append(el("h2", "card-title", "Локальный шлюз"));

    const portForm = el("form", "inline-row");
    const hostSelect = document.createElement("select");
    hostSelect.className = "input input-host";
    for (const h of ["127.0.0.1", "localhost"] as const) {
      const opt = document.createElement("option");
      opt.value = h;
      opt.textContent = h;
      if ((st?.gatewayHost ?? "127.0.0.1") === h) {
        opt.selected = true;
      }
      hostSelect.append(opt);
    }

    const portInput = document.createElement("input");
    portInput.type = "number";
    portInput.min = "1024";
    portInput.max = "65535";
    portInput.className = "input input-port";
    portInput.value = String(st?.gatewayPort ?? 18470);
    portInput.setAttribute("aria-label", "Порт шлюза");

    const savePortBtn = el("button", "btn btn-sm", "Применить");
    savePortBtn.type = "submit";
    savePortBtn.disabled = busy;

    portForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const portVal = Number(portInput.value);
      void runAction(async () => {
        const res = await sendRuntime<{ ok: boolean; state?: ExtensionStateSnapshot; error?: string }>({
          type: "SET_GATEWAY_CONFIG",
          host: hostSelect.value,
          port: portVal,
        });
        if (res?.state) {
          currentState = res.state;
        }
        showNotice(
          res?.ok ? "ok" : "error",
          res?.ok ? `Адрес шлюза обновлён: ${hostSelect.value}:${portVal}` : res?.error || "Ошибка порта",
        );
      });
    });

    portForm.append(hostSelect, portInput, savePortBtn);
    portSec.append(portForm);
    shell.append(portSec);

    // Pairing Section
    const pairSec = el("section", "card");
    pairSec.append(el("h2", "card-title", "Сопряжение (Pairing)"));

    if (st?.pairing.paired) {
      const info = el(
        "div",
        "muted-line",
        `Клиент: ${st.pairing.client_name ?? "Extension"} (${st.pairing.client_id ?? ""})`,
      );
      const extLine = el("div", "muted-line mono", `Ext ID: ${st.extensionId}`);
      const pairBtns = el("div", "btn-row");

      const recBtn = el("button", "btn btn-sm", "Переподключить WS");
      recBtn.type = "button";
      recBtn.disabled = busy;
      recBtn.addEventListener("click", () => {
        void runAction(async () => {
          await refreshState(true);
          showNotice("info", "Выполнен запрос переподключения WebSocket.");
        });
      });

      const unpairBtn = el("button", "btn btn-sm btn-danger", "Отвязать");
      unpairBtn.type = "button";
      unpairBtn.disabled = busy;
      unpairBtn.addEventListener("click", () => {
        void runAction(async () => {
          const res = await sendRuntime<{ ok: boolean; state?: ExtensionStateSnapshot }>({
            type: "UNPAIR_LOCAL",
          });
          if (res?.state) {
            currentState = res.state;
          }
          showNotice("info", "Локальная привязка расширения удалена.");
        });
      });

      pairBtns.append(recBtn, unpairBtn);
      pairSec.append(info, extLine, pairBtns);
    } else {
      const hint = el(
        "div",
        "muted-line",
        "Откройте Настройки -> «Расширение (Контур D)» в OmniAI Hub, сгенерируйте код (60 сек) и введите его ниже:",
      );
      const extLine = el(
        "div",
        "muted-line mono",
        `Extension ID: ${st?.extensionId || chrome.runtime.id}`,
      );

      const pairForm = el("form", "stack");
      const codeInput = document.createElement("input");
      codeInput.type = "text";
      codeInput.placeholder = "Код сопряжения (например, A1B2C3D4)";
      codeInput.className = "input mono";
      codeInput.maxLength = 32;
      codeInput.required = true;

      const nameInput = document.createElement("input");
      nameInput.type = "text";
      nameInput.placeholder = "Имя клиента (по умолчанию Chrome/Yandex)";
      nameInput.className = "input";
      nameInput.value = "Chrome / Yandex MV3";

      const pairBtn = el("button", "btn btn-emerald", "Сопрячь расширение");
      pairBtn.type = "submit";
      pairBtn.disabled = busy;

      pairForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const code = codeInput.value.trim();
        if (!code) {
          return;
        }
        void runAction(async () => {
          const res = await sendRuntime<{
            ok: boolean;
            state?: ExtensionStateSnapshot;
            error?: string;
          }>({
            type: "PAIR",
            pairingCode: code,
            clientName: nameInput.value.trim(),
          });
          if (res?.state) {
            currentState = res.state;
          }
          if (res?.ok) {
            showNotice("ok", "Расширение успешно сопряжено с OmniAI Hub!");
          } else {
            showNotice("error", res?.error || "Ошибка сопряжения. Проверьте код и порт.");
          }
        });
      });

      pairForm.append(codeInput, nameInput, pairBtn);
      pairSec.append(hint, extLine, pairForm);
    }
    shell.append(pairSec);

    // Quick Clip Actions Section
    const clipSec = el("section", "card");
    clipSec.append(el("h2", "card-title", "Быстрые действия с текущей страницей"));

    const clipDisabled = busy || !st?.pairing.paired;

    const obsidianBtn = el("button", "btn btn-block btn-secondary", "Сохранить в Obsidian");
    obsidianBtn.type = "button";
    obsidianBtn.disabled = clipDisabled;
    obsidianBtn.addEventListener("click", () => {
      void triggerClip("save_to_obsidian", false);
    });

    const chatBtn = el("button", "btn btn-block btn-secondary", "Отправить в чат с @obsidian");
    chatBtn.type = "button";
    chatBtn.disabled = clipDisabled;
    chatBtn.addEventListener("click", () => {
      void triggerClip("send_to_chat", true);
    });

    const pipelineRow = el("div", "stack-sm");
    const pipeSelect = document.createElement("select");
    pipeSelect.className = "input";
    for (const choice of PIPELINE_CHOICES) {
      const opt = document.createElement("option");
      opt.value = choice.id;
      opt.textContent = choice.label;
      if (choice.id === selectedPipelineId) {
        opt.selected = true;
      }
      pipeSelect.append(opt);
    }
    pipeSelect.addEventListener("change", () => {
      selectedPipelineId = pipeSelect.value;
    });

    const pipeBtn = el("button", "btn btn-block btn-emerald", "Запустить пайплайн");
    pipeBtn.type = "button";
    pipeBtn.disabled = clipDisabled;
    pipeBtn.addEventListener("click", () => {
      void triggerClip("run_pipeline", false);
    });

    pipelineRow.append(pipeSelect, pipeBtn);
    clipSec.append(obsidianBtn, chatBtn, pipelineRow);

    if (!st?.pairing.paired) {
      clipSec.append(
        el("div", "muted-line", "Сначала выполните сопряжение, чтобы разблокировать клиппинг."),
      );
    }
    shell.append(clipSec);

    // Active Handoff Sessions Section
    const sessSec = el("section", "card");
    const sessHeader = el("div", "card-head");
    const sessions = st?.sessions ?? [];
    sessHeader.append(el("h2", "card-title", `Активные Handoff-сессии (${sessions.length})`));

    if (st?.pairing.paired) {
      const syncBtn = el("button", "btn btn-xs", "Синхр.");
      syncBtn.type = "button";
      syncBtn.disabled = busy;
      syncBtn.addEventListener("click", () => {
        void runAction(async () => {
          const res = await sendRuntime<{ ok: boolean; state?: ExtensionStateSnapshot }>({
            type: "REFRESH_SESSIONS",
          });
          if (res?.state) {
            currentState = res.state;
          }
        });
      });
      sessHeader.append(syncBtn);
    }
    sessSec.append(sessHeader);

    if (sessions.length === 0) {
      sessSec.append(el("div", "muted-line", "Нет активных или недавних handoff-сессий."));
    } else {
      const list = el("div", "session-list");
      for (const s of sessions.slice(0, 10)) {
        list.append(renderSessionCard(s));
      }
      sessSec.append(list);
    }

    shell.append(sessSec);
    container.append(shell);
  }

  render();
  void refreshState(false);
}
