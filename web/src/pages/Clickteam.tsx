// Clickteam Fusion (Fase 1): resumen, frames e imágenes del juego. Los eventos todavía no se traducen.
import { useMemo, useState } from "react";
import { locale, t, tServer } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import { fmt } from "../util";
import { Gallery } from "./GameMaker";

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <tr>
      <th style={{ textAlign: "left", fontWeight: 400 }} className="muted">{k}</th>
      <td>{v}</td>
    </tr>
  );
}

export function CfOverview() {
  const { data } = useAnalysis();
  const c = data.clickteam!;
  const errors = data.warnings.filter((w) => w.level === "error");
  const cards: [string, string, string?][] = [
    [fmt(c.counts.frames), t("frames")],
    [fmt(c.counts.images), t("imágenes")],
    ...(data.stats.dialogue_lines
      ? ([
          [fmt(data.stats.dialogue_lines), t("líneas de texto"), t("{n} palabras", { n: fmt(data.stats.words) })],
          [fmt(data.stats.menus), t("opciones por clic"), t("{n} finales", { n: fmt(data.stats.endings) })],
        ] as [string, string, string?][])
      : []),
    ...(c.counts.sounds !== undefined ? ([[fmt(c.counts.sounds), t("sonidos")]] as [string, string][]) : []),
    ...(c.counts.musics !== undefined ? ([[fmt(c.counts.musics), t("músicas")]] as [string, string][]) : []),
    ...(c.counts.fonts !== undefined ? ([[fmt(c.counts.fonts), t("fuentes")]] as [string, string][]) : []),
    [`${c.window.width}×${c.window.height}`, t("ventana")],
  ];
  return (
    <div className="page">
      <header className="page-head">
        <h1>{data.game.name}</h1>
        <p className="muted">
          Clickteam Fusion {c.runtime} · build {c.build} · <span title={data.game.origin}>{data.game.origin}</span> · {t("analizado el")}{" "}
          {new Date(data.game.analyzed_at).toLocaleString(locale())}
        </p>
      </header>
      {errors.map((w, i) => (
        <div key={i} className="banner err">{tServer(w.message)}</div>
      ))}
      <div className="stat-grid">
        {cards.map(([v, l, sub]) => (
          <div key={l} className="stat">
            <div className="stat-v">{v}</div>
            <div className="stat-l">{l}</div>
            {sub && <div className="stat-s">{sub}</div>}
          </div>
        ))}
      </div>
      <div className="two-col">
        <section className="card">
          <h2>{t("Frames")}</h2>
          <p className="muted small">{t("Un frame es una pantalla del juego. El juego empieza en el primero.")}</p>
          <table className="table compact">
            <thead>
              <tr><th>#</th><th>{t("Nombre")}</th><th>{t("Tamaño")}</th><th>{t("Objetos")}</th></tr>
            </thead>
            <tbody>
              {c.frames.map((f) => (
                <tr key={f.index}>
                  <td className="muted">{f.index + 1}</td>
                  <td>{f.name}</td>
                  <td className="muted small">{f.width}×{f.height}</td>
                  <td className="muted small">{fmt(f.instances)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="card">
          <h2>{t("Datos del juego")}</h2>
          <table className="table compact">
            <tbody>
              <Row k={t("Nombre")} v={c.name} />
              <Row k={t("Autor")} v={c.author || "—"} />
              <Row k="Copyright" v={c.copyright || "—"} />
              <Row k={t("Proyecto original")} v={c.editor_file ? <code>{c.editor_file}</code> : "—"} />
              <Row k={t("Texto")} v={c.unicode ? "Unicode" : "ANSI"} />
              <Row k={t("Versión del runtime")} v={`Fusion ${c.runtime} (build ${c.build})`} />
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}

export function CfAssets() {
  const { data, assetUrl } = useAnalysis();
  const c = data.clickteam!;
  const [q, setQ] = useState("");
  const query = q.trim();
  const items = useMemo(
    () =>
      c.images
        .filter((i) => !query || String(i.handle).includes(query))
        .map((i) => ({ name: `#${i.handle}`, file: i.file, sub: `${i.width}×${i.height}` })),
    [c, query],
  );
  return (
    <div className="page">
      <header className="page-head">
        <h1>Assets</h1>
        <p className="muted">{t("Las imágenes del juego se leen y se descomprimen en memoria, sin extraer nada al disco.")}</p>
      </header>
      <div className="toolbar">
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar por número…")} />
      </div>
      {assetUrl("x") === null ? (
        <Empty>
          {t("Las vistas previas solo funcionan con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}
        </Empty>
      ) : (
        <Gallery items={items} />
      )}
    </div>
  );
}
