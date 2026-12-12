import { t, tServer } from "./i18n";
import type { Analysis, AnalysisMeta, FontData, TranslationData, TranslationEntry, TranslationJob, Translator } from "./types";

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

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Baja un archivo de la API. (Un enlace con `download` no pasa por el service worker de la web.) */
export async function download(url: string, name: string): Promise<void> {
  const r = await fetch(url);
  if (!r.ok) {
    const body = await r.json().catch(() => null);
    throw new Error(tServer(body?.detail ?? `${t("Error")} ${r.status}`));
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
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
  translation: (id: string, lang: string) => req<TranslationData>(`/api/analyses/${id}/translation?lang=${lang}`),
  saveTranslation: (id: string, entry: string, target: string, lang: string) =>
    req<TranslationEntry>(`/api/analyses/${id}/translation/${entry}?lang=${lang}`, json("PUT", { target })),
  importTranslation: (id: string, file: File, lang: string) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ imported: number; unknown: number; problems: number }>(`/api/analyses/${id}/translation/import?lang=${lang}`, { method: "POST", body: fd });
  },
  fonts: (id: string, lang: string) => req<FontData>(`/api/analyses/${id}/translation/font?lang=${lang}`),
  chooseFont: (id: string, lang: string, font: string) => req<FontData>(`/api/analyses/${id}/translation/font?lang=${lang}`, json("PUT", { id: font })),
  fontScale: (id: string, lang: string, scale: number) => req<FontData>(`/api/analyses/${id}/translation/font?lang=${lang}`, json("PUT", { scale })),
  uploadFont: (id: string, lang: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<FontData>(`/api/analyses/${id}/translation/font?lang=${lang}`, { method: "POST", body: fd });
  },
  translators: () => req<Translator[]>("/api/translators"),
  saveKey: (provider: string, key: string, url?: string) => req<{ key: string }>(`/api/translators/${provider}/key`, json("PUT", { key, url })),
  glossary: (id: string, lang: string) => req<{ terms: Record<string, string> }>(`/api/analyses/${id}/translation/glossary?lang=${lang}`),
  saveGlossary: (id: string, lang: string, terms: Record<string, string>) =>
    req<{ terms: Record<string, string> }>(`/api/analyses/${id}/translation/glossary?lang=${lang}`, json("PUT", { terms })),
  deleteKey: (provider: string) => req<{ ok: boolean }>(`/api/translators/${provider}/key`, { method: "DELETE" }),
  autoStart: (id: string, body: { provider: string; source: string; lang: string; names: boolean; model?: string; url?: string }) =>
    req<TranslationJob>(`/api/analyses/${id}/translation/auto`, json("POST", body)),
  autoState: (id: string) => req<TranslationJob>(`/api/analyses/${id}/translation/auto`),
  autoCancel: (id: string) => req<TranslationJob>(`/api/analyses/${id}/translation/auto`, { method: "DELETE" }),
};

// Análisis abiertos desde un archivo .json local (no pasan por el servidor).
export const localAnalyses = new Map<string, Analysis>();
