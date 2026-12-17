// "Servidor" dentro del navegador: un service worker contesta /api/... y le pasa el trabajo al worker de Python.

import type { AnalysisMeta } from "../types";

export const STATIC_MODE = import.meta.env.MODE === "static";

export type FileEntry = { rel: string; file: File };

let worker: Worker | null = null;
let nextId = 1;
const pending = new Map<number, { resolve: (v: any) => void; reject: (e: Error) => void }>(); // eslint-disable-line @typescript-eslint/no-explicit-any
let ready: Promise<void> | null = null;

function call(msg: Record<string, unknown>, transfer: Transferable[] = []): Promise<any> { // eslint-disable-line @typescript-eslint/no-explicit-any
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    worker!.postMessage({ id, ...msg }, transfer);
  });
}

/** Arranca el service worker y Python (la primera vez baja unos 10 MB, después queda en caché). */
export function startBackend(onStatus?: (s: string) => void): Promise<void> {
  if (ready) return ready;
  ready = (async () => {
    const base = new URL(import.meta.env.BASE_URL, location.href).href;
    if (!("serviceWorker" in navigator)) throw new Error("Este navegador no sirve: falta soporte de service workers.");
    onStatus?.("Preparando el visor…");
    // el número cambia cuando cambia sw.js: así nadie se queda con la versión anterior
    const script = `${base}sw.js?v=3`;
    await navigator.serviceWorker.register(script);
    const reg = await navigator.serviceWorker.ready;
    const changed = (ms: number) =>
      new Promise<boolean>((r) => {
        const timer = setTimeout(() => r(false), ms);
        navigator.serviceWorker.addEventListener("controllerchange", () => (clearTimeout(timer), r(true)), { once: true });
      });
    for (let tries = 0; navigator.serviceWorker.controller?.scriptURL !== script; tries++) {
      // Tras una recarga forzada (Ctrl+Shift+R) la página arranca sin service worker y nadie la reclama sola:
      // se le pide que lo haga y, si igual no queda controlada, se recarga una vez de forma normal.
      reg.active?.postMessage({ type: "claim" });
      if (await changed(3000)) continue;
      if (tries >= 2) {
        if (!sessionStorage.getItem("sw-reload")) {
          sessionStorage.setItem("sw-reload", "1");
          location.reload();
          await new Promise(() => {});
        }
        throw new Error("No se pudo preparar el visor: recargá la página.");
      }
    }
    sessionStorage.removeItem("sw-reload");
    navigator.serviceWorker.addEventListener("message", async (ev) => {
      if (ev.data?.type !== "api") return;
      const port = ev.ports[0];
      try {
        const { method, path, query, body, filename } = ev.data;
        const r = await call({ type: "api", method, path, query, body, filename }, body ? [body] : []);
        port.postMessage(r, typeof r.body === "string" ? [] : [r.body]);
      } catch (e) {
        port.postMessage({ status: 500, ctype: "application/json", body: JSON.stringify({ detail: (e as Error).message }) });
      }
    });
    worker = new Worker(new URL("./pyworker.ts", import.meta.url), { type: "module" });
    worker.onmessage = (ev) => {
      const p = pending.get(ev.data.id);
      if (!p) return;
      pending.delete(ev.data.id);
      if (ev.data.ok) p.resolve(ev.data);
      else p.reject(new Error(ev.data.error));
    };
    onStatus?.("Cargando Python en el navegador (la primera vez tarda un rato)…");
    await call({ type: "init", base });
  })();
  ready.catch(() => (ready = null));
  return ready;
}

export async function analyzeEntries(entries: FileEntry[]): Promise<AnalysisMeta> {
  await startBackend();
  const r = await call({ type: "analyze", entries });
  return JSON.parse(r.result);
}

export async function analyzeZipFile(file: File): Promise<AnalysisMeta> {
  await startBackend();
  const r = await call({ type: "analyze", zip: file });
  return JSON.parse(r.result);
}

/** Archivos de un `<input webkitdirectory>`. */
export function entriesFromInput(files: FileList): FileEntry[] {
  return [...files].map((f) => ({ rel: (f as File & { webkitRelativePath: string }).webkitRelativePath || f.name, file: f }));
}

/** Carpeta soltada con el mouse: hay que pedir las entradas antes de cualquier `await`. */
export function readDropped(dt: DataTransfer): Promise<FileEntry[]> {
  const roots = [...dt.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean) as FileSystemEntry[];
  const out: FileEntry[] = [];
  const walk = async (e: FileSystemEntry, prefix: string): Promise<void> => {
    if (e.isFile) {
      const file = await new Promise<File>((res, rej) => (e as FileSystemFileEntry).file(res, rej));
      out.push({ rel: prefix + e.name, file });
    } else if (e.isDirectory) {
      const reader = (e as FileSystemDirectoryEntry).createReader();
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((res, rej) => reader.readEntries(res, rej));
        if (!batch.length) break;
        for (const c of batch) await walk(c, `${prefix}${e.name}/`);
      }
    }
  };
  return Promise.all(roots.map((r) => walk(r, ""))).then(() => out);
}
