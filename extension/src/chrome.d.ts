// Minimal ambient MV3 Chrome API declarations (offline-friendly, zero external @types packages).

declare namespace chrome {
  namespace runtime {
    const id: string;
    const lastError: { message?: string } | undefined;

    interface MessageSender {
      tab?: chrome.tabs.Tab;
      id?: string;
      url?: string;
    }

    function getURL(path: string): string;
    function sendMessage<M = unknown, R = unknown>(message: M): Promise<R>;

    const onInstalled: {
      addListener(callback: (details: { reason: string }) => void): void;
    };
    const onStartup: {
      addListener(callback: () => void): void;
    };
    const onMessage: {
      addListener(
        callback: (
          message: unknown,
          sender: MessageSender,
          sendResponse: (response?: unknown) => void,
        ) => boolean | void,
      ): void;
    };
  }

  namespace storage {
    interface StorageArea {
      get<T = Record<string, unknown>>(keys?: string | string[] | null): Promise<T>;
      set(items: Record<string, unknown>): Promise<void>;
      remove(keys: string | string[]): Promise<void>;
    }
    const local: StorageArea;
  }

  namespace alarms {
    interface Alarm {
      name: string;
      scheduledTime: number;
      periodInMinutes?: number;
    }
    function create(
      name: string,
      alarmInfo: { delayInMinutes?: number; periodInMinutes?: number },
    ): Promise<void>;
    function clear(name?: string): Promise<boolean>;
    const onAlarm: {
      addListener(callback: (alarm: Alarm) => void): void;
    };
  }

  namespace contextMenus {
    interface CreateProperties {
      id: string;
      title: string;
      contexts: string[];
    }
    interface OnClickData {
      menuItemId: string | number;
      selectionText?: string;
      pageUrl?: string;
    }
    function create(createProperties: CreateProperties, callback?: () => void): void;
    function removeAll(callback?: () => void): void;
    const onClicked: {
      addListener(callback: (info: OnClickData, tab?: chrome.tabs.Tab) => void): void;
    };
  }

  namespace tabs {
    interface Tab {
      id?: number;
      windowId?: number;
      url?: string;
      title?: string;
      active?: boolean;
    }
    function query(queryInfo: {
      active?: boolean;
      currentWindow?: boolean;
      url?: string | string[];
    }): Promise<Tab[]>;
    function create(createProperties: { url: string; active?: boolean }): Promise<Tab>;
    function update(
      tabId: number,
      updateProperties: { active?: boolean; url?: string },
    ): Promise<Tab>;
    function sendMessage<M = unknown, R = unknown>(tabId: number, message: M): Promise<R>;
    function get(tabId: number): Promise<Tab>;
    const onUpdated: {
      addListener(
        callback: (
          tabId: number,
          changeInfo: { status?: string; url?: string },
          tab: Tab,
        ) => void,
      ): void;
      removeListener(
        callback: (
          tabId: number,
          changeInfo: { status?: string; url?: string },
          tab: Tab,
        ) => void,
      ): void;
    };
    const onRemoved: {
      addListener(callback: (tabId: number) => void): void;
    };
  }

  namespace scripting {
    interface InjectionTarget {
      tabId: number;
    }
    function executeScript<Args extends unknown[], Result = unknown>(injection: {
      target: InjectionTarget;
      world?: "ISOLATED" | "MAIN";
      files?: string[];
      func?: (...args: Args) => Result;
      args?: Args;
    }): Promise<Array<{ result: Result }>>;
  }

  namespace sidePanel {
    function setPanelBehavior(options: { openPanelOnActionClick?: boolean }): Promise<void>;
    function open(options: { windowId?: number; tabId?: number }): Promise<void>;
  }

  namespace action {
    function setBadgeText(details: { text: string }): Promise<void>;
    function setBadgeBackgroundColor(details: { color: string }): Promise<void>;
  }
}
