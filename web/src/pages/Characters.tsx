import { t } from "../i18n";
import { useMemo, useState } from "react";
import { Empty, LabelLink } from "../components";
import { useAnalysis } from "../store";
import { fmt, stripTags } from "../util";

export default function Characters({ selected }: { selected: string | null }) {
  const { data, link, chars } = useAnalysis();
  const [showSilent, setShowSilent] = useState(false);
  const list = data.characters.filter((c) => showSilent || c.lines > 0);
  const totalLines = Math.max(1, data.characters.reduce((a, c) => a + c.lines, 0));
  const sel = selected ? chars.get(selected) : undefined;

  return (
    <div className="page split">
      <div className="split-main">
        <header className="page-head">
          <h1>{t("Personajes")}</h1>
          <p className="muted">
            {t("{n} personajes con diálogo. Los que no tienen", { n: data.stats.characters })} <code>define</code> {t("aparecen como “sin definir”.")}
          </p>
        </header>
        <label className="check">
          <input type="checkbox" checked={showSilent} onChange={(e) => setShowSilent(e.target.checked)} />{" "}
          {t("Mostrar personajes definidos que nunca hablan")}
        </label>
        <div className="char-grid">
          {list.map((c) => (
            <a key={c.id} href={link("personajes", c.id)} className={`char-card ${selected === c.id ? "active" : ""}`}>
              <div className="char-avatar" style={{ background: c.color }}>
                {(c.name || "?").replace(/[^\p{L}\p{N}]/gu, "").slice(0, 1).toUpperCase() || "?"}
              </div>
              <div className="char-info">
                <strong style={{ color: c.color }}>{c.name}</strong>
                <span className="small muted">
                  {c.literal ? t("nombre literal") : c.id === "narrator" ? t("narración") : <code>{c.id}</code>}
                  {!c.defined && ` · ${t("sin definir")}`}
                  {c.kind === "nvl" && " · NVL"}
                </span>
                <div className="bar thin">
                  <div style={{ width: `${(100 * c.lines) / totalLines}%`, background: c.color }} />
                </div>
                <span className="small">
                  {t("{n} líneas", { n: fmt(c.lines) })} · {t("{n} palabras", { n: fmt(c.words) })} · {((100 * c.lines) / totalLines).toFixed(1)}%
                </span>
              </div>
            </a>
          ))}
        </div>
      </div>
      {sel && <CharDetail id={sel.id} />}
    </div>
  );
}

function CharDetail({ id }: { id: string }) {
  const { data, chars, link } = useAnalysis();
  const c = chars.get(id)!;
  const [limit, setLimit] = useState(100);
  const lines = useMemo(() => data.dialogue.filter((d) => d.who === id), [data, id]);
  return (
    <aside className="split-side card">
      <a className="icon-btn close" href={link("personajes")}>
        ✕
      </a>
      <h2 style={{ color: c.color }}>{c.name}</h2>
      <p className="small muted">
        {c.defined && c.file ? (
          <>
            {t("Definido en")} {c.file}:{c.line}
          </>
        ) : c.literal ? (
          t("Aparece con su nombre escrito directamente en el guion.")
        ) : c.id === "narrator" ? (
          t("Texto sin personaje.")
        ) : (
          t("Se usa en el guion pero no tiene define.")
        )}
        {c.image && <> · {t("imagen")}: <code>{c.image}</code></>}
      </p>
      {c.first && (
        <p className="small">
          {t("Aparece por primera vez en")} <LabelLink name={c.first.label} line={c.first.line} />
        </p>
      )}
      <h4>{t("Escenas donde habla")}</h4>
      <div className="chips">
        {c.labels.slice(0, 60).map((l) => (
          <a key={l.label} className="chip" href={link("guion", l.label)}>
            {l.label} <span className="muted">{l.count}</span>
          </a>
        ))}
        {c.labels.length > 60 && <span className="muted small">{t("y {n} más", { n: c.labels.length - 60 })}</span>}
      </div>
      <h4>{t("Sus líneas")} ({fmt(lines.length)})</h4>
      {lines.length === 0 && <Empty>{t("No tiene diálogos.")}</Empty>}
      <ul className="lines">
        {lines.slice(0, limit).map((d, i) => (
          <li key={i}>
            <a href={link("guion", `${d.label}:${d.line}`)} className="small muted">
              {d.label}
            </a>
            <div>{stripTags(d.text)}</div>
          </li>
        ))}
      </ul>
      {lines.length > limit && (
        <button className="ghost" onClick={() => setLimit(limit + 200)}>
          {t("Mostrar más")}
        </button>
      )}
    </aside>
  );
}
