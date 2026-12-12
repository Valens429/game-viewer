/// <reference lib="webworker" />
// Worker que corre el analizador (Python, vía Pyodide) dentro del navegador.

type Msg =
  | { id: number; type: "init"; base: string }
  | { id: number; type: "analyze"; entries?: { rel: string; file: File }[]; zip?: File }
  | { id: number; type: "api"; method: string; path: string; query: Record<string, string> };

// eslint-disable-next-line @typescript-eslint/no-explicit-any
let webapi: any = null;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let pyodide: any = null;

async function init(base: string) {
  if (webapi) return;
  const mod = await import(/* @vite-ignore */ `${base}pyodide/pyodide.mjs`);
  pyodide = await mod.loadPyodide({ indexURL: `${base}pyodide/` });
  const sources: Record<string, string> = await (await fetch(`${base}rmview-src.json`)).json();
  pyodide.FS.mkdirTree("/app/rmview");
  for (const [name, text] of Object.entries(sources)) pyodide.FS.writeFile(`/app/rmview/${name}`, text);
  pyodide.runPython('import sys; sys.path.insert(0, "/app")');
  webapi = pyodide.pyimport("rmview.webapi");
}

self.onmessage = async (ev: MessageEvent<Msg>) => {
  const m = ev.data;
  try {
    if (m.type === "init") {
      await init(m.base);
      (self as unknown as Worker).postMessage({ id: m.id, ok: true });
    } else if (m.type === "analyze") {
      const out: string = m.zip ? webapi.analyze(undefined, m.zip) : webapi.analyze(m.entries);
      (self as unknown as Worker).postMessage({ id: m.id, ok: true, result: out });
    } else if (m.type === "api") {
      const res = webapi.handle(m.method, m.path, JSON.stringify(m.query));
      const [status, ctype, body] = res.toJs() as [number, string, string | Uint8Array];
      res.destroy?.();
      if (typeof body === "string") {
        (self as unknown as Worker).postMessage({ id: m.id, ok: true, status, ctype, body });
      } else {
        const copy = body.slice().buffer;
        (self as unknown as Worker).postMessage({ id: m.id, ok: true, status, ctype, body: copy }, [copy]);
      }
    }
  } catch (e) {
    const msg = String((e as Error)?.message ?? e);
    // Los errores de Python traen todo el traceback: lo útil es la última línea
    const last = msg.trim().split("\n").filter(Boolean).pop() ?? msg;
    (self as unknown as Worker).postMessage({ id: m.id, ok: false, error: last.replace(/^\w*(Error|Exception):\s*/, "") || last });
  }
};
