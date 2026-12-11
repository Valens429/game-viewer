import { t } from "../i18n";
import { useEffect, useMemo, useRef, useState } from "react";
import { CharName, Empty, FlagPills, MediaCtx, ScriptBody, SrcRef } from "../components";
import { labelTitle, useAnalysis } from "../store";
import { fmt, norm, stripTags } from "../util";

function parseTarget(t: string | null): { label: string | null; line: number | null } {
  if (!t) return { label: null, line: null };
  const m = /^(.*):(\d+)$/.exec(t);
  return m ? { label: m[1], line: Number(m[2]) } : { label: t, line: null };
}

export default function Script({ target }: { target: string | null }) {
  const ctx = useAnalysis();
  const { data, labels, link, assetUrl } = ctx;
  const { label: labelName, line } = parseTarget(target);
  const current = (labelName && labels.get(labelName)) || labels.get(data.game.entry ?? "") || data.labels[0];
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [who, setWho] = useState("");
  const [showTech, setShowTech] = useState(false);
  const canPreview = assetUrl("x") !== null;
  const [showMedia, setShowMedia] = useState(canPreview);
  const bodyRef = useRef<HTMLDivElement>(null);

  // Lista de labels agrupada por archivo.
  const groups = useMemo(() => {
    const nf = norm(filter.trim());
    const g = new Map<string, typeof data.labels>();
    for (const l of data.labels) {
      if (nf && !norm(l.name).includes(nf) && !norm(l.title ?? "").includes(nf)) continue;
      if (!g.has(l.file)) g.set(l.file, []);
      g.get(l.file)!.push(l);
    }
    return [...g.entries()];
  }, [data, filter]);

  const results = useMemo(() => {
    const nq = norm(q.trim());
    if (nq.length < 2 && !who) return null;
    return data.dialogue.filter(
      (d) => (!who || d.who === who) && (nq.length < 2 || norm(stripTags(d.text)).includes(nq)),
    );
  }, [data, q, who]);

  useEffect(() => {
    if (!line || !bodyRef.current) {
      bodyRef.current?.scrollTo({ top: 0 });
      return;
    }
    const el = bodyRef.current.querySelector(`[data-line="${line}"]`);
    el?.scrollIntoView({ block: "center" });
  }, [current, line, results]);

  if (!current) return <Empty>{t("Este juego no tiene labels.")}</Empty>;
  const speakers = data.characters.filter((c) => c.lines > 0);

  return (
    <div className="script-page">
      <aside className="label-list">
        <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t("Filtrar labels…")} />
        <div className="label-scroll">
          {groups.map(([file, ls]) => (
            <div key={file}>
              <div className="file-head" title={file}>{ctx.fileTitles.get(file) ?? file}</div>
              {ls.map((l) => (
                <a
                  key={l.name}
                  href={link("guion", l.name)}
                  className={`label-item ${l.name === current.name && !results ? "active" : ""} ${l.flags.unreachable ? "dim" : ""}`}
                >
                  <span className="label-dot">
                    {l.flags.start ? "▶" : l.flags.ending ? "🏁" : l.flags.has_menu ? "◆" : l.flags.subroutine ? "↪" : "·"}
                  </span>
                  <span title={l.name}>{l.title ?? l.name}</span>
                  <span className="muted small right">{l.words ? fmt(l.words) : ""}</span>
                </a>
              ))}
            </div>
          ))}
        </div>
      </aside>

      <div className="script-main">
        <div className="toolbar">
          <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar texto en todo el juego…")} />
          <select value={who} onChange={(e) => setWho(e.target.value)}>
            <option value="">{t("Todos los personajes")}</option>
            {speakers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <label className="check">
            <input type="checkbox" checked={showTech} onChange={(e) => setShowTech(e.target.checked)} />{" "}
            {t("Mostrar código y efectos")}
          </label>
          {canPreview && (
            <label className="check">
              <input type="checkbox" checked={showMedia} onChange={(e) => setShowMedia(e.target.checked)} /> {t("Imágenes y audio")}
            </label>
          )}
        </div>

        <div className="script-scroll" ref={bodyRef}>
          {results ? (
            <div className="results">
              <p className="muted small">
                {t("{n} resultados", { n: fmt(results.length) })}{results.length > 500 ? ` ${t("(se muestran los primeros 500)")}` : ""}
                {" · "}
                <button
                  className="link"
                  onClick={() => {
                    setQ("");
                    setWho("");
                  }}
                >
                  {t("volver al guion")}
                </button>
              </p>
              {results.slice(0, 500).map((d, i) => (
                <a key={i} className="result" href={link("guion", `${d.label}:${d.line}`)} onClick={() => setQ("")}>
                  <span className="small muted">
                    {d.label} · <SrcRef file={d.file} line={d.line} />
                  </span>
                  <span>
                    {d.kind === "choice" ? <span className="pill menu">{t("opción")}</span> : d.who && d.who !== "narrator" && <><CharName id={d.who} plain />: </>}
                    {stripTags(d.text)}
                  </span>
                </a>
              ))}
            </div>
          ) : (
            <>
              <header className="label-head">
                <h1>{labelTitle(ctx, current.name)}</h1>
                <p className="muted small">
                  {current.title && <code>{current.name}</code>} <SrcRef file={current.file} line={current.line} />
                  {current.params && <code> {current.params}</code>} · {t("{n} líneas", { n: fmt(current.lines) })} · {t("{n} palabras", { n: fmt(current.words) })}{" "}
                  <FlagPills flags={current.flags} />
                </p>
                <p>
                  <a className="btn ghost small" href={link("mapa", current.name)}>
                    {t("Ver en el mapa")}
                  </a>
                </p>
              </header>
              {current.body.length === 0 ? (
                <Empty>{t("Esta label está vacía.")}</Empty>
              ) : (
                <MediaCtx.Provider value={canPreview && showMedia}>
                  <ScriptBody nodes={current.body} highlight={line} showTech={showTech} />
                </MediaCtx.Provider>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
