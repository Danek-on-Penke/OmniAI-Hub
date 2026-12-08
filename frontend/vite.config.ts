import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

function resolveDataDir(): string {
  if (process.env.OMNIAI_DATA_DIR && process.env.OMNIAI_DATA_DIR.trim() !== "") {
    return path.resolve(process.env.OMNIAI_DATA_DIR);
  }
  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
  return path.join(localAppData, "OmniAIHub");
}

function devSessionBridgePlugin(): Plugin {
  return {
    name: "omniai-dev-session-bridge",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/__omniai_dev_session", (_req, res) => {
        const sessionPath = path.join(resolveDataDir(), "run", "dev-session.json");
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.setHeader("Cache-Control", "no-store");
        try {
          if (!fs.existsSync(sessionPath)) {
            res.statusCode = 200;
            res.end(JSON.stringify({ available: false }));
            return;
          }
          const raw = fs.readFileSync(sessionPath, "utf-8");
          const parsed = JSON.parse(raw) as Record<string, unknown>;
          res.statusCode = 200;
          res.end(JSON.stringify({ available: true, ...parsed }));
        } catch (err) {
          res.statusCode = 200;
          res.end(
            JSON.stringify({
              available: false,
              error: err instanceof Error ? err.message : "Failed to read dev-session.json",
            }),
          );
        }
      });
    },
  };
}

function stripMonacoCdnDefaultsPlugin(): Plugin {
  return {
    name: "omniai-strip-monaco-cdn-defaults",
    enforce: "pre",
    transform(code, id) {
      if (id.replace(/\\/g, "/").includes("@monaco-editor/loader")) {
        return {
          code: code.replace(
            /https:\/\/cdn\.jsdelivr\.net\/npm\/monaco-editor@[^'"`]+/g,
            "/monaco-local-only",
          ),
          map: null,
        };
      }
      return null;
    },
  };
}

const MONACO_WORKER_KEYS = ["editor", "css", "html", "json", "ts"] as const;
type MonacoWorkerKey = (typeof MONACO_WORKER_KEYS)[number];

const VIRTUAL_MONACO_WORKERS_ID = "virtual:monaco-workers";
const RESOLVED_VIRTUAL_MONACO_WORKERS_ID = `\0${VIRTUAL_MONACO_WORKERS_ID}`;
const MONACO_WORKER_DEV_PREFIX = "/__monaco_workers/";

function resolvePrebuiltMonacoWorkers(): Record<MonacoWorkerKey, string> {
  const assetsDir = path.resolve(
    __dirname,
    "node_modules",
    "monaco-editor",
    "min",
    "vs",
    "assets",
  );
  const files = fs.existsSync(assetsDir) ? fs.readdirSync(assetsDir) : [];
  const result = {} as Record<MonacoWorkerKey, string>;

  for (const key of MONACO_WORKER_KEYS) {
    const prefix = `${key}.worker-`;
    const match = files.find((name) => name.startsWith(prefix) && name.endsWith(".js"));
    if (!match) {
      throw new Error(
        `Prebuilt Monaco worker for "${key}" not found in ${assetsDir}. Ensure monaco-editor is installed.`,
      );
    }
    result[key] = path.join(assetsDir, match);
  }
  return result;
}

function localMonacoWorkersPlugin(): Plugin {
  let isServe = false;
  let basePath = "/";
  let workerFiles: Record<MonacoWorkerKey, string> | null = null;

  const getWorkerFiles = (): Record<MonacoWorkerKey, string> => {
    if (!workerFiles) {
      workerFiles = resolvePrebuiltMonacoWorkers();
    }
    return workerFiles;
  };

  return {
    name: "omniai-local-monaco-workers",
    enforce: "pre",
    configResolved(config) {
      isServe = config.command === "serve";
      basePath = config.base || "/";
    },
    transform(code, id) {
      const norm = id.replace(/\\/g, "/");
      if (
        norm.includes("monaco-editor/esm/vs/languages/features/") &&
        norm.endsWith("/workerManager.js")
      ) {
        const replaced = code.replace(
          /new Worker\(new URL\(['"](css|html|json|ts)\.worker\.js['"],\s*import\.meta\.url\),\s*\{\s*type:\s*["']module["']\s*\}\)/g,
          (_full, kind: string) =>
            `new Worker(__omniaiMonacoWorkers.${kind}, { name: "${kind}-worker" })`,
        );
        if (replaced !== code) {
          return {
            code: `import __omniaiMonacoWorkers from ${JSON.stringify(VIRTUAL_MONACO_WORKERS_ID)};\n${replaced}`,
            map: null,
          };
        }
      }
      return null;
    },
    configureServer(server) {
      const files = getWorkerFiles();
      server.middlewares.use((req, res, next) => {
        const reqPath = (req.url || "").split("?")[0];
        if (!reqPath.startsWith(MONACO_WORKER_DEV_PREFIX)) {
          next();
          return;
        }
        const rawName = reqPath.slice(MONACO_WORKER_DEV_PREFIX.length);
        const key = MONACO_WORKER_KEYS.find((k) => `${k}.worker.js` === rawName);
        if (!key) {
          res.statusCode = 404;
          res.end("Unknown Monaco worker");
          return;
        }
        res.setHeader("Content-Type", "application/javascript; charset=utf-8");
        res.setHeader("Cache-Control", "public, max-age=3600");
        fs.createReadStream(files[key]).pipe(res);
      });
    },
    resolveId(id) {
      if (id === VIRTUAL_MONACO_WORKERS_ID) {
        return RESOLVED_VIRTUAL_MONACO_WORKERS_ID;
      }
      return null;
    },
    load(id) {
      if (id !== RESOLVED_VIRTUAL_MONACO_WORKERS_ID) {
        return null;
      }
      const files = getWorkerFiles();
      if (isServe) {
        const cleanBase = basePath.endsWith("/") ? basePath.slice(0, -1) : basePath;
        const entries = MONACO_WORKER_KEYS.map(
          (key) => `  ${key}: ${JSON.stringify(`${cleanBase}${MONACO_WORKER_DEV_PREFIX}${key}.worker.js`)},`,
        );
        return `export default {\n${entries.join("\n")}\n};\n`;
      }

      const entries = MONACO_WORKER_KEYS.map((key) => {
        const refId = this.emitFile({
          type: "asset",
          name: `${key}.worker.js`,
          source: fs.readFileSync(files[key]),
        });
        return `  ${key}: import.meta.ROLLUP_FILE_URL_${refId},`;
      });
      return `export default {\n${entries.join("\n")}\n};\n`;
    },
  };
}

function personalThemesIsolationPlugin(): Plugin {
  const isDisabled = process.env.VITE_ENABLE_PERSONAL_THEMES === "false";
  const PERSONAL_APPLE_ASSET_RE =
    /(?:personal-apple-liquid\.css|apple-liquid-(?:light|dark)-bg\.(?:jpg|jpeg|png|webp))(?:\?.*)?$/i;
  const STUB_ASSET_ID = "\0omniai-personal-disabled";

  return {
    name: "omniai-personal-themes-isolation",
    enforce: "pre",
    transformIndexHtml(html) {
      if (!isDisabled) return html;
      return html.replace("var allowPersonal = true;", "var allowPersonal = false;");
    },
    resolveId(source) {
      if (!isDisabled) return null;
      const clean = source.replace(/\\/g, "/");
      if (!PERSONAL_APPLE_ASSET_RE.test(clean)) return null;
      return STUB_ASSET_ID;
    },
    load(id) {
      if (id === STUB_ASSET_ID) return "export default null;";
      return null;
    },
  };
}

export default defineConfig({
  plugins: [
    react(),
    personalThemesIsolationPlugin(),
    devSessionBridgePlugin(),
    stripMonacoCdnDefaultsPlugin(),
    localMonacoWorkersPlugin(),
  ],
  optimizeDeps: {
    exclude: ["@monaco-editor/loader"],
  },
  build: {
    chunkSizeWarningLimit: 4500,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const norm = id.replace(/\\/g, "/");
          if (norm.includes("/node_modules/monaco-editor/") || norm.includes("/node_modules/@monaco-editor/")) {
            return "monaco";
          }
          if (norm.includes("/node_modules/@xterm/")) {
            return "xterm";
          }
          return undefined;
        },
      },
    },
  },
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
  },
});
