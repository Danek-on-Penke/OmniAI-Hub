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

export default defineConfig({
  plugins: [react(), devSessionBridgePlugin(), stripMonacoCdnDefaultsPlugin()],
  optimizeDeps: {
    exclude: ["@monaco-editor/loader"],
  },
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
  },
});
