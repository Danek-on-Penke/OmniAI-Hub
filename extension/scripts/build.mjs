import { existsSync, mkdirSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const extensionRoot = path.resolve(__dirname, "..");
const distDir = path.join(extensionRoot, "dist");

const esbuildPath = path.resolve(
  extensionRoot,
  "../frontend/node_modules/esbuild/lib/main.js",
);

if (!existsSync(esbuildPath)) {
  throw new Error(
    `Local esbuild binary not found at ${esbuildPath}. Ensure frontend dependencies are available.`,
  );
}

const esbuild = await import(pathToFileURL(esbuildPath).href);

rmSync(distDir, { recursive: true, force: true });
mkdirSync(distDir, { recursive: true });

await esbuild.build({
  entryPoints: [
    path.join(extensionRoot, "src/background.ts"),
    path.join(extensionRoot, "src/content.ts"),
    path.join(extensionRoot, "src/popup.ts"),
    path.join(extensionRoot, "src/sidepanel.ts"),
  ],
  outdir: distDir,
  bundle: true,
  format: "iife",
  platform: "browser",
  target: ["chrome120"],
  sourcemap: false,
  minify: false,
  logLevel: "info",
});

const expectedOutputs = [
  "dist/background.js",
  "dist/content.js",
  "dist/popup.js",
  "dist/sidepanel.js",
];

for (const rel of expectedOutputs) {
  const full = path.join(extensionRoot, rel);
  if (!existsSync(full)) {
    throw new Error(`Expected built asset missing: ${full}`);
  }
}

console.log("[omniai-extension] Build succeeded:", expectedOutputs.join(", "));
