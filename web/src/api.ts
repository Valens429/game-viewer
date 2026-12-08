import { t, tServer } from "./i18n";
import type { Analysis, AnalysisMeta } from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let msg = `${t("Error")} ${r.status}`;
    try {
      const body = await r.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* respuesta sin JSON */
    }
    throw new Error(tServer(msg));
  }
  return r.json() as Promise<T>;
}

export const api = {
  list: () => req<AnalysisMeta[]>("/api/analyses"),
  get: (id: string) => req<Analysis>(`/api/analyses/${id}`),
  remove: (id: string) => req<{ ok: boolean }>(`/api/analyses/${id}`, { method: "DELETE" }),
  analyzePath: (path: string) =>
    req<AnalysisMeta>("/api/analyze/path", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    }),
  analyzeZip: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<AnalysisMeta>("/api/analyze/upload", { method: "POST", body: fd });
  },
};

// Análisis abiertos desde un archivo .json local (no pasan por el servidor).
export const localAnalyses = new Map<string, Analysis>();
