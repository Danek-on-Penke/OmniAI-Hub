/** Content script for OmniAI Hub Smart-Handoff (Contour D adapters, page context extraction, floating widget). */

import type {
  HandoffDispatchPayload,
  HandoffReturnFormat,
  HandoffTargetSite,
  PageContextSnapshot,
  TabCommandMessage,
  WebBridgeExecStatus,
  WebBridgeExecutePayload,
} from "./types";

interface SiteAdapter {
  site: HandoffTargetSite;
  displayName: string;
  hostPatterns: RegExp[];
  loginPathPatterns: RegExp[];
  loginSelectors: string[];
  inputSelectors: string[];
  responseSelectors: string[];
}

const SITE_ADAPTERS: Record<HandoffTargetSite, SiteAdapter> = {
  claude_free: {
    site: "claude_free",
    displayName: "Claude Web",
    hostPatterns: [/^([a-z0-9-]+\.)?claude\.ai$/i],
    loginPathPatterns: [/^\/login/i, /^\/oauth/i],
    loginSelectors: ['button[data-testid="login-button"]', 'a[href*="/login"]'],
    inputSelectors: [
      'div.ProseMirror[contenteditable="true"]',
      'div[contenteditable="true"][enterkeyhint="enter"]',
      'fieldset div[contenteditable="true"]',
      "textarea",
    ],
    responseSelectors: [
      'div[data-testid="chat-message-assistant"]',
      "div.font-claude-message",
      "article",
      "main .prose",
    ],
  },
  gamma: {
    site: "gamma",
    displayName: "Gamma App",
    hostPatterns: [/^([a-z0-9-]+\.)?gamma\.app$/i],
    loginPathPatterns: [/^\/signin/i, /^\/login/i, /^\/signup/i],
    loginSelectors: ['a[href*="/signin"]', 'a[href*="/login"]'],
    inputSelectors: [
      'textarea[placeholder*="Describe"]',
      'textarea[placeholder*="topic"]',
      "textarea",
      'div[contenteditable="true"]',
    ],
    responseSelectors: [
      'a[href*="/docs/"]',
      '[data-testid="deck-title"]',
      "main h1, main h2",
      "main",
    ],
  },
  alice_ai: {
    site: "alice_ai",
    displayName: "Alice AI",
    hostPatterns: [/^alice\.yandex\.ru$/i, /^(www\.)?ya\.ru$/i],
    loginPathPatterns: [/passport\.yandex/i],
    loginSelectors: ['a[href*="passport.yandex"]'],
    inputSelectors: [
      'textarea[placeholder*="Спросите"]',
      'textarea[placeholder*="Задайте"]',
      "textarea",
      'div[contenteditable="true"]',
    ],
    responseSelectors: [
      ".alice-message__text",
      '[class*="assistant"]',
      '[class*="answer"]',
      "main",
    ],
  },
  suno: {
    site: "suno",
    displayName: "Suno AI",
    hostPatterns: [/^([a-z0-9-]+\.)?suno\.(com|ai)$/i],
    loginPathPatterns: [/^\/sign-in/i, /^\/login/i],
    loginSelectors: ['button[data-testid="sign-in-button"]', 'a[href*="/sign-in"]'],
    inputSelectors: [
      'textarea[placeholder*="lyrics"]',
      'textarea[placeholder*="Describe"]',
      'textarea[placeholder*="song"]',
      "textarea",
      'div[contenteditable="true"]',
    ],
    responseSelectors: [
      'a[href*="/song/"]',
      "audio[src]",
      '[data-testid="song-title"]',
      "main",
    ],
  },
};

const WIDGET_HOST_ID = "omniai-hub-handoff-host";

interface ActiveOverlayState {
  sessionId: string;
  targetSite: HandoffTargetSite;
  returnFormat: HandoffReturnFormat;
  promptText: string;
  injected: boolean;
  statusMessage: string;
  statusKind: "info" | "warn" | "error" | "ok";
}

let activeOverlay: ActiveOverlayState | null = null;

function detectCurrentSite(hostname = window.location.hostname): HandoffTargetSite | null {
  for (const adapter of Object.values(SITE_ADAPTERS)) {
    if (adapter.hostPatterns.some((re) => re.test(hostname))) {
      return adapter.site;
    }
  }
  return null;
}

function queryFirstVisible(selectors: string[]): HTMLElement | null {
  for (const selector of selectors) {
    try {
      const nodes = document.querySelectorAll<HTMLElement>(selector);
      for (const el of nodes) {
        const rect = el.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0) {
          return el;
        }
      }
      if (nodes.length > 0) {
        return nodes[0];
      }
    } catch {
      // Skip invalid selector cleanly
    }
  }
  return null;
}

function queryLatestText(selectors: string[]): string {
  for (const selector of selectors) {
    try {
      const nodes = document.querySelectorAll<HTMLElement>(selector);
      if (nodes.length === 0) {
        continue;
      }
      for (let i = nodes.length - 1; i >= 0; i -= 1) {
        const txt = (nodes[i].innerText || nodes[i].textContent || "").trim();
        if (txt.length > 0) {
          return txt;
        }
      }
    } catch {
      // Ignore malformed selector
    }
  }
  return "";
}

function isLoginRequired(adapter: SiteAdapter): boolean {
  const path = window.location.pathname;
  if (adapter.loginPathPatterns.some((re) => re.test(path))) {
    return true;
  }
  return queryFirstVisible(adapter.loginSelectors) !== null && queryFirstVisible(adapter.inputSelectors) === null;
}

function extractPromptText(payload: Record<string, unknown>): string {
  for (const key of ["prompt", "topic", "text", "lyrics", "query", "concept"]) {
    const val = payload[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  const entries = Object.entries(payload);
  if (entries.length === 0) {
    return "";
  }
  return JSON.stringify(payload, null, 2);
}

function insertIntoEditable(target: HTMLElement, text: string): boolean {
  target.focus();
  if (target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement) {
    const proto =
      target instanceof HTMLTextAreaElement
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) {
      setter.call(target, text);
    } else {
      target.value = text;
    }
    target.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  if (target.isContentEditable) {
    const selection = window.getSelection();
    if (selection) {
      const range = document.createRange();
      range.selectNodeContents(target);
      selection.removeAllRanges();
      selection.addRange(range);
      const ok = document.execCommand("insertText", false, text);
      if (ok) {
        target.dispatchEvent(
          new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }),
        );
        return true;
      }
    }
    target.textContent = text;
    target.dispatchEvent(new InputEvent("input", { bubbles: true }));
    return true;
  }
  return false;
}

function collectPageContext(): PageContextSnapshot {
  const selected = window.getSelection()?.toString().trim() ?? "";
  const rawBody = (document.body?.innerText || "").replace(/\s+/g, " ").trim();
  return {
    title: document.title || window.location.hostname,
    url: window.location.href,
    selected_text: selected.slice(0, 12000),
    page_excerpt: rawBody.slice(0, 2500),
    detected_site: detectCurrentSite(),
  };
}

function captureSiteOutput(
  site: HandoffTargetSite,
  returnFormat: HandoffReturnFormat,
): Record<string, unknown> {
  const adapter = SITE_ADAPTERS[site];
  const userSelection = window.getSelection()?.toString().trim() ?? "";
  const domText = userSelection || queryLatestText(adapter.responseSelectors);

  const result: Record<string, unknown> = {
    source_site: site,
    source_url: window.location.href,
    page_title: document.title,
    return_format: returnFormat,
    captured_at: new Date().toISOString(),
  };

  if (domText) {
    result.text = domText.slice(0, 32000);
    result.markdown = domText.slice(0, 32000);
  }

  if (site === "gamma" || returnFormat === "presentation_url") {
    const deckLink =
      document.querySelector<HTMLAnchorElement>('a[href*="/docs/"], a[href*="gamma.app/docs/"]')?.href ||
      (window.location.href.includes("/docs/") ? window.location.href : "");
    if (deckLink) {
      result.presentation_url = deckLink;
    }
  }

  if (site === "suno" || returnFormat === "audio_url") {
    const audioEl = document.querySelector<HTMLAudioElement>("audio[src]");
    const songLink = document.querySelector<HTMLAnchorElement>('a[href*="/song/"]');
    const audioUrl = audioEl?.src || songLink?.href || (window.location.href.includes("/song/") ? window.location.href : "");
    if (audioUrl) {
      result.audio_url = audioUrl;
    }
  }

  return result;
}

async function copyTextSafely(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

async function readClipboardSafely(): Promise<string> {
  try {
    const txt = await navigator.clipboard.readText();
    return txt.trim();
  } catch {
    return "";
  }
}

function reportStatus(
  sessionId: string,
  status: "INJECTED" | "AWAITING_USER_ACTION" | "FAILED",
  detail: string,
): void {
  void chrome.runtime.sendMessage({
    type: "CONTENT_REPORT_STATUS",
    sessionId,
    status,
    detail,
  });
}

function removeOverlay(): void {
  activeOverlay = null;
  const host = document.getElementById(WIDGET_HOST_ID);
  if (host) {
    host.remove();
  }
}

function renderOverlay(): void {
  if (!activeOverlay) {
    removeOverlay();
    return;
  }
  const state = activeOverlay;
  const adapter = SITE_ADAPTERS[state.targetSite];

  let host = document.getElementById(WIDGET_HOST_ID);
  if (!host) {
    host = document.createElement("div");
    host.id = WIDGET_HOST_ID;
    document.documentElement.appendChild(host);
  }
  const shadow = host.shadowRoot ?? host.attachShadow({ mode: "open" });

  const statusColors: Record<ActiveOverlayState["statusKind"], string> = {
    info: "#38bdf8",
    warn: "#f59e0b",
    error: "#f87171",
    ok: "#34d399",
  };

  shadow.innerHTML = "";

  const style = document.createElement("style");
  style.textContent = `
    :host { all: initial; }
    .omniai-card {
      position: fixed;
      right: 20px;
      bottom: 20px;
      z-index: 2147483647;
      width: 340px;
      max-width: calc(100vw - 32px);
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid #334155;
      border-radius: 12px;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      font-size: 13px;
      line-height: 1.45;
      padding: 14px;
    }
    .omniai-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 8px;
    }
    .omniai-title {
      font-weight: 600;
      font-size: 13px;
      color: #ffffff;
    }
    .omniai-pill {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: #1e293b;
      border: 1px solid #334155;
      color: #cbd5e1;
    }
    .omniai-status {
      font-size: 12px;
      padding: 8px 10px;
      border-radius: 8px;
      background: #1e293b;
      border-left: 3px solid ${statusColors[state.statusKind]};
      margin-bottom: 10px;
      color: #e2e8f0;
    }
    .omniai-preview {
      font-size: 11px;
      color: #94a3b8;
      background: #020617;
      border: 1px solid #1e293b;
      border-radius: 6px;
      padding: 6px 8px;
      max-height: 68px;
      overflow-y: auto;
      margin-bottom: 10px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .omniai-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    button {
      border: 1px solid transparent;
      border-radius: 8px;
      padding: 7px 10px;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      font-family: inherit;
    }
    button:disabled { opacity: 0.6; cursor: wait; }
    .btn-primary {
      background: #10b981;
      color: #052e16;
      flex: 1 1 auto;
    }
    .btn-primary:hover { background: #34d399; }
    .btn-secondary {
      background: #1e293b;
      color: #e2e8f0;
      border-color: #334155;
    }
    .btn-secondary:hover { background: #334155; }
    .btn-danger {
      background: transparent;
      color: #fda4af;
      border-color: #4c0519;
    }
    .btn-danger:hover { background: #4c0519; color: #ffffff; }
  `;

  const card = document.createElement("div");
  card.className = "omniai-card";

  const head = document.createElement("div");
  head.className = "omniai-head";

  const title = document.createElement("span");
  title.className = "omniai-title";
  title.textContent = `OmniAI Handoff · ${adapter.displayName}`;

  const pill = document.createElement("span");
  pill.className = "omniai-pill";
  pill.textContent = `#${state.sessionId.slice(0, 8)}`;

  head.append(title, pill);

  const statusBox = document.createElement("div");
  statusBox.className = "omniai-status";
  statusBox.textContent = state.statusMessage;

  card.append(head, statusBox);

  if (state.promptText) {
    const preview = document.createElement("div");
    preview.className = "omniai-preview";
    preview.textContent = state.promptText.slice(0, 260) + (state.promptText.length > 260 ? "…" : "");
    card.append(preview);
  }

  const actions = document.createElement("div");
  actions.className = "omniai-actions";

  const captureBtn = document.createElement("button");
  captureBtn.type = "button";
  captureBtn.className = "btn-primary";
  captureBtn.textContent = "Забрать ответ";
  captureBtn.addEventListener("click", async () => {
    await executeCapture(false);
  });

  const clipboardBtn = document.createElement("button");
  clipboardBtn.type = "button";
  clipboardBtn.className = "btn-secondary";
  clipboardBtn.textContent = "В буфер / Из буфера";
  clipboardBtn.addEventListener("click", async () => {
    await executeCapture(true);
  });

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn-danger";
  cancelBtn.textContent = "Отмена";
  cancelBtn.addEventListener("click", () => {
    const sid = state.sessionId;
    removeOverlay();
    void chrome.runtime.sendMessage({
      type: "CONTENT_CANCEL_SESSION",
      sessionId: sid,
    });
  });

  actions.append(captureBtn, clipboardBtn, cancelBtn);
  card.append(actions);
  shadow.append(style, card);
}

async function executeCapture(useClipboardFallback: boolean): Promise<Record<string, unknown>> {
  if (!activeOverlay) {
    return {};
  }
  const current = activeOverlay;
  const captured = captureSiteOutput(current.targetSite, current.returnFormat);

  if (useClipboardFallback || !captured.text) {
    if (captured.text && typeof captured.text === "string") {
      await copyTextSafely(captured.text);
    } else {
      const clipText = await readClipboardSafely();
      if (clipText) {
        captured.text = clipText;
        captured.markdown = clipText;
      } else if (current.promptText) {
        const copiedPrompt = await copyTextSafely(current.promptText);
        if (copiedPrompt) {
          current.statusKind = "info";
          current.statusMessage =
            "Промпт скопирован в буфер (Ctrl+V). После генерации выделите ответ или скопируйте его и нажмите «Забрать ответ».";
          renderOverlay();
          return captured;
        }
      }
    }
  }

  if (!captured.text && !captured.audio_url && !captured.presentation_url) {
    current.statusKind = "warn";
    current.statusMessage =
      "Не найден текст ответа на странице. Выделите нужный фрагмент мышкой или скопируйте ответ в буфер обмена и повторите.";
    renderOverlay();
    return captured;
  }

  current.statusKind = "info";
  current.statusMessage = "Отправка результата в OmniAI Hub...";
  renderOverlay();

  try {
    const res = (await chrome.runtime.sendMessage({
      type: "CONTENT_SUBMIT_CAPTURE",
      sessionId: current.sessionId,
      result: captured,
      fallbackClipboard: useClipboardFallback,
    })) as { ok?: boolean; error?: string } | undefined;

    if (res && res.ok) {
      current.statusKind = "ok";
      current.statusMessage = "Результат успешно передан в OmniAI Hub!";
      renderOverlay();
      setTimeout(() => {
        if (activeOverlay?.sessionId === current.sessionId) {
          removeOverlay();
        }
      }, 1500);
    } else {
      current.statusKind = "error";
      current.statusMessage = res?.error || "Не удалось отправить результат в OmniAI Hub.";
      renderOverlay();
    }
  } catch (err) {
    current.statusKind = "error";
    current.statusMessage = err instanceof Error ? err.message : "Ошибка связи с расширением.";
    renderOverlay();
  }

  return captured;
}

function handleDispatch(dispatch: HandoffDispatchPayload): void {
  const adapter = SITE_ADAPTERS[dispatch.target_site];
  const promptText = extractPromptText(dispatch.payload);

  const loginNeeded = isLoginRequired(adapter);
  let inserted = false;

  if (!loginNeeded && promptText) {
    const inputEl = queryFirstVisible(adapter.inputSelectors);
    if (inputEl) {
      inserted = insertIntoEditable(inputEl, promptText);
    }
  }

  if (loginNeeded) {
    activeOverlay = {
      sessionId: dispatch.session_id,
      targetSite: dispatch.target_site,
      returnFormat: dispatch.return_format,
      promptText,
      injected: false,
      statusKind: "warn",
      statusMessage: `Требуется вход в ${adapter.displayName}. Авторизуйтесь на странице, затем используйте промпт ниже и нажмите «Забрать ответ».`,
    };
    reportStatus(
      dispatch.session_id,
      "AWAITING_USER_ACTION",
      `Login required on ${adapter.displayName}`,
    );
  } else if (inserted) {
    activeOverlay = {
      sessionId: dispatch.session_id,
      targetSite: dispatch.target_site,
      returnFormat: dispatch.return_format,
      promptText,
      injected: true,
      statusKind: "ok",
      statusMessage:
        "Промпт вставлен в поле ввода. Отправьте запрос вручную на сайте и нажмите «Забрать ответ».",
    };
    reportStatus(dispatch.session_id, "INJECTED", `Prompt injected on ${adapter.displayName}`);
    reportStatus(
      dispatch.session_id,
      "AWAITING_USER_ACTION",
      "Waiting for user submission and capture confirmation",
    );
  } else {
    void copyTextSafely(promptText);
    activeOverlay = {
      sessionId: dispatch.session_id,
      targetSite: dispatch.target_site,
      returnFormat: dispatch.return_format,
      promptText,
      injected: false,
      statusKind: "warn",
      statusMessage:
        "Поле ввода не найдено (селекторы не совпали). Промпт скопирован в буфер — вставьте через Ctrl+V и нажмите «Забрать ответ».",
    };
    reportStatus(
      dispatch.session_id,
      "AWAITING_USER_ACTION",
      "Input selector miss; clipboard fallback active",
    );
  }

  renderOverlay();
}

function sleepJitter(minMs: number, maxMs: number): Promise<void> {
  const lo = Math.max(15, minMs);
  const hi = Math.max(lo, maxMs);
  const wait = Math.round(lo + Math.random() * (hi - lo));
  return new Promise((resolve) => setTimeout(resolve, wait));
}

function reportWebBridgeStatus(
  task: WebBridgeExecutePayload,
  status: WebBridgeExecStatus,
  detail: string,
): void {
  void chrome.runtime.sendMessage({
    type: "WEB_BRIDGE_REPORT_STATUS",
    requestId: task.request_id,
    adapterId: task.adapter_id,
    status,
    detail,
    tabUrl: window.location.href,
  });
}

async function humanTypeIntoElement(
  target: HTMLElement,
  text: string,
  mode: "paste_with_jitter" | "chunked_type",
  minMs: number,
  maxMs: number,
): Promise<boolean> {
  target.focus();
  await sleepJitter(Math.floor(minMs / 2), Math.floor(maxMs / 2));

  if (mode === "paste_with_jitter") {
    const ok = insertIntoEditable(target, text);
    await sleepJitter(minMs, maxMs);
    return ok;
  }

  let current = "";
  const chunkSize = 20;
  for (let idx = 0; idx < text.length; idx += chunkSize) {
    current += text.slice(idx, idx + chunkSize);
    insertIntoEditable(target, current);
    await sleepJitter(Math.max(18, Math.floor(minMs / 4)), Math.max(45, Math.floor(maxMs / 4)));
  }
  await sleepJitter(minMs, maxMs);
  return true;
}

function countResponseNodes(selectors: string[]): number {
  for (const sel of selectors) {
    try {
      const nodes = document.querySelectorAll(sel);
      if (nodes.length > 0) {
        return nodes.length;
      }
    } catch {
      // ignore invalid selector
    }
  }
  return 0;
}

async function executeWebBridgeTask(task: WebBridgeExecutePayload): Promise<void> {
  const { selectors, human_behavior: hb } = task;

  // 1. Passive CAPTCHA & Login detection (strictly passive — NEVER click or attempt to solve challenges)
  const captchaHit = queryFirstVisible(selectors.captcha_indicators);
  if (captchaHit !== null) {
    reportWebBridgeStatus(
      task,
      "CAPTCHA_REQUIRED",
      `Сайт ${task.display_name} запросил проверку безопасности.`,
    );
    return;
  }

  const loginIndicators = selectors.login_indicators ?? [];
  const loginPathHit = /\/(login|signin|sign-in|sign_in|auth|oauth)\b/i.test(
    window.location.pathname,
  );
  const inputEl = queryFirstVisible(selectors.input);
  if (loginPathHit || (queryFirstVisible(loginIndicators) !== null && inputEl === null)) {
    reportWebBridgeStatus(
      task,
      "LOGIN_REQUIRED",
      `Сайт ${task.display_name} требует входа в аккаунт.`,
    );
    return;
  }

  if (!inputEl) {
    reportWebBridgeStatus(
      task,
      "LOGIN_REQUIRED",
      `Поле ввода ${task.display_name} недоступно (проверьте авторизацию во вкладке).`,
    );
    return;
  }

  const baselineCount = countResponseNodes(selectors.response_container);
  const baselineText = queryLatestText(selectors.response_container);

  reportWebBridgeStatus(task, "TYPING", `Ввод запроса в ${task.display_name}...`);
  await sleepJitter(hb.min_delay_ms, hb.max_delay_ms);

  const typed = await humanTypeIntoElement(
    inputEl,
    task.prompt,
    hb.typing_mode,
    hb.min_delay_ms,
    hb.max_delay_ms,
  );
  if (!typed) {
    reportWebBridgeStatus(task, "FAILED", `Не удалось ввести текст в поле ${task.display_name}.`);
    return;
  }

  const submitBtn = queryFirstVisible(selectors.submit_button);
  if (submitBtn) {
    submitBtn.click();
  } else {
    inputEl.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }),
    );
  }

  reportWebBridgeStatus(task, "STREAMING", `Ожидание потока ответа от ${task.display_name}...`);

  let finished = false;
  let sseReceived = false;
  let domEmittedLen = 0;
  let fullCollected = "";
  let lastGrowthAt = Date.now();

  const onWindowSseMessage = (ev: MessageEvent): void => {
    if (finished || ev.origin !== window.location.origin) {
      return;
    }
    const data = ev.data as
      | { __omniai_wb_sse?: boolean; requestId?: string; delta?: string; status?: number }
      | undefined;
    if (!data || !data.__omniai_wb_sse || data.requestId !== task.request_id) {
      return;
    }
    if (data.status === 429) {
      cleanup();
      reportWebBridgeStatus(task, "RATE_LIMITED", `${task.display_name} вернул 429 Rate Limit.`);
      return;
    }
    if (typeof data.delta === "string" && data.delta.length > 0) {
      sseReceived = true;
      fullCollected += data.delta;
      lastGrowthAt = Date.now();
      void chrome.runtime.sendMessage({
        type: "WEB_BRIDGE_STREAM_CHUNK",
        requestId: task.request_id,
        adapterId: task.adapter_id,
        deltaText: data.delta,
        source: "network_sse",
      });
    }
  };

  const syncDomProgress = (): void => {
    if (finished) return;
    if (queryFirstVisible(selectors.captcha_indicators) !== null) {
      cleanup();
      reportWebBridgeStatus(
        task,
        "CAPTCHA_REQUIRED",
        `Сайт ${task.display_name} запросил проверку безопасности во время ответа.`,
      );
      return;
    }
    if (sseReceived) {
      return;
    }
    const currCount = countResponseNodes(selectors.response_container);
    const latestText = queryLatestText(selectors.response_container);
    const isNewAssistantTurn =
      currCount > baselineCount || (latestText.length > 0 && latestText !== baselineText);
    if (!isNewAssistantTurn) {
      return;
    }
    if (latestText.length > domEmittedLen) {
      const delta = latestText.slice(domEmittedLen);
      domEmittedLen = latestText.length;
      fullCollected = latestText;
      lastGrowthAt = Date.now();
      void chrome.runtime.sendMessage({
        type: "WEB_BRIDGE_STREAM_CHUNK",
        requestId: task.request_id,
        adapterId: task.adapter_id,
        deltaText: delta,
        source: "dom_observer",
      });
    }
  };

  const observer = new MutationObserver(() => {
    syncDomProgress();
  });
  if (document.body) {
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
    });
  }
  window.addEventListener("message", onWindowSseMessage);

  const startedAt = Date.now();
  const settleTimer = window.setInterval(() => {
    if (finished) return;
    syncDomProgress();
    const stopVisible = queryFirstVisible(selectors.stop_button) !== null;
    const idleMs = Date.now() - lastGrowthAt;
    const totalElapsedMs = Date.now() - startedAt;

    if (fullCollected.length > 0 && !stopVisible && idleMs >= 1100) {
      const source = sseReceived ? "network_sse" : "dom_observer";
      const finalText = fullCollected;
      cleanup();
      void chrome.runtime.sendMessage({
        type: "WEB_BRIDGE_STREAM_COMPLETED",
        requestId: task.request_id,
        adapterId: task.adapter_id,
        finalText,
        source,
      });
      return;
    }

    if (totalElapsedMs > 95_000) {
      cleanup();
      reportWebBridgeStatus(
        task,
        "FAILED",
        `Таймаут ожидания ответа от ${task.display_name}.`,
      );
    }
  }, 350);

  function cleanup(): void {
    if (finished) return;
    finished = true;
    observer.disconnect();
    window.removeEventListener("message", onWindowSseMessage);
    window.clearInterval(settleTimer);
  }
}

const winMarker = window as unknown as { __omniaiHubContentLoaded?: boolean };
if (!winMarker.__omniaiHubContentLoaded) {
  winMarker.__omniaiHubContentLoaded = true;

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    const cmd = message as TabCommandMessage | undefined;
    if (!cmd || typeof cmd.type !== "string") {
      return false;
    }

    if (cmd.type === "EXTRACT_PAGE_CONTEXT") {
      sendResponse({ ok: true, context: collectPageContext() });
      return false;
    }

    if (cmd.type === "DISPATCH_HANDOFF") {
      handleDispatch(cmd.dispatch);
      sendResponse({ ok: true });
      return false;
    }

    if (cmd.type === "EXECUTE_WEB_BRIDGE") {
      void executeWebBridgeTask(cmd.task);
      sendResponse({ ok: true });
      return false;
    }

    if (cmd.type === "TRIGGER_CAPTURE") {
      if (!activeOverlay || activeOverlay.sessionId !== cmd.sessionId) {
        const site = detectCurrentSite() ?? "claude_free";
        activeOverlay = {
          sessionId: cmd.sessionId,
          targetSite: site,
          returnFormat: "markdown",
          promptText: "",
          injected: true,
          statusKind: "info",
          statusMessage: "Захват результата со страницы...",
        };
      }
      void executeCapture(false).then((result) => {
        sendResponse({ ok: true, result });
      });
      return true;
    }

    if (cmd.type === "CLEAR_OVERLAY") {
      if (!cmd.sessionId || activeOverlay?.sessionId === cmd.sessionId) {
        removeOverlay();
      }
      sendResponse({ ok: true });
      return false;
    }

    return false;
  });
}
