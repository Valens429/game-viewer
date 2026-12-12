import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

/** Versión para el navegador (`--mode static`): copia Pyodide y el código Python del analizador junto con la página. */
function staticAssets(outDir: string): Plugin {
  return {
    name: "rmview-static-assets",
    apply: "build",
    closeBundle() {
      const py = resolve(__dirname, "node_modules/pyodide");
      const dst = resolve(outDir, "pyodide");
      mkdirSync(dst, { recursive: true });
      for (const f of ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]) {
        cpSync(resolve(py, f), resolve(dst, f));
      }
      const src = resolve(__dirname, "../core/rmview");
      const files: Record<string, string> = {};
      for (const f of readdirSync(src)) if (f.endsWith(".py") && f !== "server.py" && f !== "cli.py") files[f] = readFileSync(resolve(src, f), "utf8");
      // la traducción, menos las rutas del servidor local (usan FastAPI)
      for (const f of readdirSync(resolve(src, "translate"))) if (f.endsWith(".py") && f !== "api.py") files[`translate/${f}`] = readFileSync(resolve(src, "translate", f), "utf8");
      writeFileSync(resolve(outDir, "rmview-src.json"), JSON.stringify(files));
    },
  };
}

export default defineConfig(({ mode }) => {
  const isStatic = mode === "static";
  const outDir = isStatic ? "../dist-web" : "../core/rmview/web_dist";
  return {
    plugins: [react(), ...(isStatic ? [staticAssets(resolve(__dirname, outDir))] : [])],
    base: isStatic ? "./" : "/",
    worker: { format: "es" as const },
    build: {
      outDir,
      emptyOutDir: true,
      chunkSizeWarningLimit: 1500,
    },
    server: {
      port: 5173,
      proxy: { "/api": "http://127.0.0.1:8777" },
    },
  };
});
