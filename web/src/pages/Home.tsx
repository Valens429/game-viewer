import { t, locale } from "../i18n";
import { useEffect, useRef, useState } from "react";
import { api, localAnalyses } from "../api";
import { href, navigate } from "../router";
import type { Analysis, AnalysisMeta } from "../types";
import { fmt } from "../util";
import { LangSwitch } from "../LangSwitch";
import { APP_NAME, applyEngine } from "../engine";
import { STATIC_MODE, analyzeEntries, analyzeZipFile, entriesFromInput, readDropped, startBackend } from "../browser/backend";

export default function Home() {
  useEffect(() => applyEngine(null), []);
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [recent, setRecent] = useState<AnalysisMeta[] | null>(null);
  const [drag, setDrag] = useState(false);
  const zipInput = useRef<HTMLInputElement>(null);
  const jsonInput = useRef<HTMLInputElement>(null);
  const dirInput = useRef<HTMLInputElement>(null);

  const loadRecent = () => api.list().then(setRecent, () => setRecent([]));
  useEffect(() => {
    if (!STATIC_MODE) {
      loadRecent();
      return;
    }
    setRecent([]);
    // arranca el "servidor" del navegador en segundo plano, para que el primer análisis no espere
    startBackend().then(loadRecent, (e: Error) => setError(e.message));
  }, []);

  async function run(label: string, fn: () => Promise<AnalysisMeta>) {
    setBusy(label);
    setError(null);
    try {
      const meta = await fn();
      navigate(href(meta.id, "resumen"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function onZip(file: File | undefined) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setError(t("Subí un archivo .zip con la carpeta del juego."));
      return;
    }
    run(t("Analizando {name}…", { name: file.name }), () => (STATIC_MODE ? analyzeZipFile(file) : api.analyzeZip(file)));
  }

  function onDirFiles(list: FileList | null | undefined) {
    if (!list || !list.length) return;
    const entries = entriesFromInput(list);
    run(t("Analizando {name}…", { name: entries[0].rel.split("/")[0] }), () => analyzeEntries(entries));
  }

  async function onDropStatic(dt: DataTransfer) {
    const first = dt.files[0];
    if (dt.items.length === 1 && first && first.name.toLowerCase().endsWith(".zip")) return onZip(first);
    setBusy(t("Leyendo la carpeta…"));
    try {
      const entries = await readDropped(dt);
      if (!entries.length) throw new Error(t("No encontré archivos: soltá la carpeta del juego o un .zip."));
      await run(t("Analizando {name}…", { name: entries[0].rel.split("/")[0] }), () => analyzeEntries(entries));
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  }

  async function onJson(file: File | undefined) {
    if (!file) return;
    try {
      const data = JSON.parse(await file.text()) as Analysis;
      if (!data.game || !data.graph) throw new Error(t("El archivo no es un análisis de Game Viewer"));
      const id = `local-${Date.now()}`;
      localAnalyses.set(id, data);
      navigate(href(id, "resumen"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="home">
      <div className="home-lang">
        <LangSwitch />
      </div>
      <header className="home-head">
        <span className="logo big">GV</span>
        <div>
          <h1>{APP_NAME}</h1>
          <p className="muted">{t("Abrí un juego y el visor detecta el motor: mapas o rooms, eventos, decisiones, personajes, variables y todo el texto. Cambia los textos y el color según el motor.")}</p>
          <div className="engine-chips">
            <span className="chip-engine renpy">Ren'Py</span>
            <span className="chip-engine rpgmaker">RPG Maker</span>
            <span className="chip-engine gamemaker">GameMaker</span>
            <span className="chip-engine clickteam">Clickteam Fusion</span>
          </div>
        </div>
      </header>

      <section className="card">
        <h2>{t("Analizar un juego")}</h2>
        {!STATIC_MODE && <form
          className="path-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (path.trim()) run(t("Analizando…"), () => api.analyzePath(path));
          }}
        >
          <input
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder={t("Ruta de la carpeta del juego o del proyecto, p. ej. C:\\Juegos\\MiJuego")}
            disabled={!!busy}
          />
          <button type="submit" disabled={!!busy || !path.trim()}>
            {t("Analizar")}
          </button>
        </form>}
        <p className="hint">
          {t("La carpeta del juego (donde está el .exe, el data.win o la carpeta game/), un proyecto de GameMaker (.yyp) o un archivo .zip.")}
        </p>
        {STATIC_MODE && (
          <div className="row-actions">
            <button disabled={!!busy} onClick={() => dirInput.current?.click()}>
              {t("Elegir la carpeta del juego")}
            </button>
            <button className="ghost" disabled={!!busy} onClick={() => zipInput.current?.click()}>
              {t("Elegir un .zip")}
            </button>
            <input
              ref={dirInput}
              type="file"
              hidden
              multiple
              webkitdirectory=""
              onChange={(e) => {
                onDirFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
        )}

        <div
          className={`dropzone ${drag ? "drag" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            if (STATIC_MODE) void onDropStatic(e.dataTransfer);
            else onZip(e.dataTransfer.files[0]);
          }}
          onClick={() => (STATIC_MODE ? dirInput.current?.click() : zipInput.current?.click())}
        >
          <strong>{STATIC_MODE ? t("Arrastrá la carpeta del juego (o un .zip) acá") : t("Arrastrá un .zip del juego acá")}</strong>
          <span className="muted">{STATIC_MODE ? t("Todo se analiza en tu navegador: no se sube ningún archivo.") : t("o hacé clic para elegirlo")}</span>
          <input ref={zipInput} type="file" accept=".zip" hidden onChange={(e) => onZip(e.target.files?.[0])} />
        </div>

        <div className="row-actions">
          <button className="ghost" onClick={() => jsonInput.current?.click()}>
            {t("Abrir un análisis .json guardado")}
          </button>
          <input ref={jsonInput} type="file" accept=".json" hidden onChange={(e) => onJson(e.target.files?.[0])} />
        </div>

        {busy && (
          <div className="busy">
            <div className="spinner" /> {busy}
          </div>
        )}
        {error && <p className="err">{error}</p>}
      </section>

      <section className="card">
        <h2>{t("Análisis recientes")}</h2>
        {recent === null && <p className="muted">{t("Cargando…")}</p>}
        {recent?.length === 0 && <p className="muted">{t("Todavía no analizaste ningún juego.")}</p>}
        <ul className="recent">
          {recent?.map((r) => (
            <li key={r.id}>
              <a href={href(r.id, "resumen")}>
                <strong>{r.name}</strong>
                {r.version && <span className="muted"> v{r.version}</span>}
                <span className="muted small block">
                  {t("{n} palabras", { n: fmt(r.words) })} · {t("{n} labels", { n: r.labels })} · {t("{n} decisiones", { n: r.menus })} · {t("{n} finales", { n: r.endings })} ·{" "}
                  {new Date(r.analyzed_at).toLocaleString(locale())}
                </span>
                {r.errors > 0 && <span className="pill warn">{t("{n} problemas", { n: r.errors })}</span>}
              </a>
              <button
                className="icon-btn"
                title={t("Borrar análisis")}
                onClick={async () => {
                  await api.remove(r.id);
                  loadRecent();
                }}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      </section>
      <p className="muted small center">
        {STATIC_MODE ? t("Todo se procesa en este navegador, sin subir nada, y nunca se ejecuta código del juego. Lee") : t("Todo se procesa en tu PC y nunca se ejecuta código del juego. Lee")} <code>Data/*.rxdata</code> {t("y")}{" "}
        <code>Game.rgssad</code> {t("(XP) y")} <code>data/*.json</code> {t("(MV/MZ), y muestra imágenes y audio aunque estén cifrados.")}
      </p>
    </div>
  );
}
