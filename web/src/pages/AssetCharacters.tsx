import { t } from "../i18n";
import { useMemo, useRef, useState } from "react";
import { parseDefault, type Env, type Py } from "../pyeval";
import { downloadBlob, Lightbox, composeToBlob } from "../lightbox";
import { realPath, SpriteView, type Picks } from "../sprites";
import { useAnalysis } from "../store";
import type { SpriteNode } from "../types";
import { fmt } from "../util";

const NONE = "__none__";

/** Personajes que el juego arma con piezas (cuerpo, ojos, boca…): elegís pose y piezas y se ve armado. */
export default function AssetCharacters() {
  const { data, assetUrl } = useAnalysis();
  const sp = data.assets.sprites;
  const chars = sp?.characters ?? [];
  const [tag, setTag] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [showRest, setShowRest] = useState(false);
  if (!sp || chars.length === 0) return null;
  // personajes de verdad: tienen piezas intercambiables (variables) o varias poses
  const isChar = (c: (typeof chars)[number]) => Object.keys(c.vars).length >= 2 || c.dolls.length >= 3;
  const main = chars.filter(isChar);
  const rest = chars.filter((c) => !isChar(c));
  const base = showRest ? [...main, ...rest] : main;
  const shown = base.filter((c) => !q || c.tag.toLowerCase().includes(q.toLowerCase()));
  const cur = chars.find((c) => c.tag === tag) ?? null;
  const canPreview = assetUrl("x") !== null;

  return (
    <section className="card">
      <h2>{t("Personajes armados")} ({main.length})</h2>
      <p className="muted small">
        {t("Estos juegos guardan a cada personaje en piezas (cuerpo, cabeza, ojos, boca, cola…) que se combinan según variables. Elegí un personaje y probá combinaciones.")}
      </p>
      {!canPreview && <p className="muted small">{t("Para ver las imágenes hay que abrir el juego por ruta.")}</p>}
      {chars.length > 10 && (
        <input className="var-filter" placeholder={t("filtrar personajes…")} value={q} onChange={(e) => setQ(e.target.value)} />
      )}
      <div className="char-tabs">
        {shown.map((c) => (
          <button key={c.tag} className={`chip-btn ${c.tag === tag ? "on" : ""}`} onClick={() => setTag(c.tag === tag ? null : c.tag)}>
            {c.tag} <span className="muted small">{c.dolls.length}</span>
          </button>
        ))}
      </div>
      {rest.length > 0 && (
        <button className="link" onClick={() => setShowRest(!showRest)}>
          {showRest ? t("Ocultar fondos y otras imágenes armadas") : t("Ver también fondos, cajas de texto y otras imágenes armadas ({n})", { n: rest.length })}
        </button>
      )}
      {cur && <Builder key={cur.tag} tag={cur.tag} />}
    </section>
  );
}

function Builder({ tag }: { tag: string }) {
  const { data, assetUrl } = useAnalysis();
  const sp = data.assets.sprites!;
  const c = sp.characters.find((x) => x.tag === tag)!;
  const [doll, setDoll] = useState(c.dolls[0]);
  const viewRef = useRef<HTMLDivElement>(null);
  const [big, setBig] = useState<{ src: string; title: string; filename: string; revoke?: boolean } | null>(null);
  const closeBig = () => {
    if (big?.revoke) URL.revokeObjectURL(big.src);
    setBig(null);
  };
  const compose = () => (viewRef.current ? composeToBlob(viewRef.current) : Promise.resolve(null));
  const armadoName = `${tag}-${doll.replace(/\s+/g, "_")}.png`;
  const onPreview = async () => {
    const blob = await compose();
    if (blob) setBig({ src: URL.createObjectURL(blob), title: `${tag} · ${doll}`, filename: armadoName, revoke: true });
  };
  const onDownload = async () => {
    const blob = await compose();
    if (blob) downloadBlob(blob, armadoName);
  };
  // análisis viejos guardan las piezas como "../images/x.png": se buscan contra los archivos del juego
  const pieceUrl = (f: string) => assetUrl(realPath(data.assets.files.image, f));
  const openPiece = (f: string) => {
    const src = pieceUrl(f);
    if (src) setBig({ src, title: f.split("/").pop()!, filename: f.split("/").pop()! });
  };

  const defaults = useMemo(() => {
    const env: Env = {};
    for (const v of data.variables) {
      const d = parseDefault(v.default);
      if (d !== undefined) env[v.name] = d;
    }
    return env;
  }, [data.variables]);
  const [env, setEnv] = useState<Env>(defaults);
  const [picks, setPicks] = useState<Picks>({});

  const node: SpriteNode | undefined = sp.defs[doll]?.node;
  const layered = node?.k === "layered" ? node : null;

  const setVar = (k: string, v: string) => {
    const e = { ...env };
    const opt = c.vars[k].find((x) => String(x) === v);
    if (v === NONE) e[k] = null;
    else e[k] = (opt ?? v) as Py;
    setEnv(e);
  };

  return (
    <div className="builder">
      <div className="builder-view">
        <div ref={viewRef} className="builder-stage">
          <SpriteView name={doll} env={env} picks={picks} height={380} />
        </div>
      </div>
      <div className="builder-ctl">
        <label className="var-cell wide">
          <span>{t("Pose")}</span>
          <select value={doll} onChange={(e) => setDoll(e.target.value)}>
            {c.dolls.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
        </label>
        {layered &&
          layered.groups.map((g) => (
            <label key={g.name} className="var-cell wide">
              <span>{g.name || t("(sin grupo)")}</span>
              <select
                value={picks[g.name] ?? g.attrs.find((a) => a.default)?.name ?? NONE}
                onChange={(e) => setPicks({ ...picks, [g.name]: e.target.value })}
              >
                <option value={NONE}>{t("(ninguno)")}</option>
                {g.attrs.map((a) => (
                  <option key={a.name}>{a.name}</option>
                ))}
              </select>
            </label>
          ))}
        {Object.entries(c.vars).map(([k, vals]) => (
          <label key={k} className="var-cell wide">
            <code>{k}</code>
            <select value={env[k] == null ? NONE : String(env[k])} onChange={(e) => setVar(k, e.target.value)}>
              <option value={NONE}>{t("(ninguno)")}</option>
              {vals
                .filter((v) => v !== null)
                .map((v) => (
                  <option key={String(v)}>{String(v)}</option>
                ))}
            </select>
          </label>
        ))}
        <div className="builder-actions">
          <button className="btn-chip" onClick={onPreview}>{t("Ver en grande")}</button>
          <button className="btn-chip" onClick={onDownload}>{t("Descargar PNG")}</button>
        </div>
        <p className="muted small">
          {t("{p} pose(s) · {q} pieza(s) · {i} imágenes", { p: c.dolls.length, q: c.parts.length, i: fmt(c.files.length) })}
        </p>
      </div>
      <div className="builder-files">
        <h3 className="small muted">{t("Todas las piezas")} ({c.files.length + c.extras.length})</h3>
        <div className="gallery small-thumbs">
          {[...c.files, ...c.extras].slice(0, 300).map((f) => (
            <figure key={f} title={f} className="clickable" onClick={() => openPiece(f)}>
              <img loading="lazy" src={pieceUrl(f) ?? undefined} alt="" />
              <figcaption>{f.split("/").pop()!.replace(/\.[^.]+$/, "")}</figcaption>
            </figure>
          ))}
        </div>
        {c.files.length + c.extras.length > 300 && <p className="muted small">{t("Mostrando 300.")}</p>}
      </div>
      {big && <Lightbox src={big.src} title={big.title} filename={big.filename} onClose={closeBig} />}
    </div>
  );
}
