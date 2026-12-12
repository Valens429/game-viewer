import { t, tServer, locale } from "../i18n";
import { CharName, LabelLink } from "../components";
import { useAnalysis } from "../store";
import { bytes, fmt, minutes } from "../util";
import { GmOverview } from "./GameMaker";
import { CfOverview } from "./Clickteam";

export default function Overview() {
  const { data } = useAnalysis();
  return data.clickteam ? <CfOverview /> : data.gamemaker ? <GmOverview /> : <StoryOverview />;
}

function StoryOverview() {
  const { data, link } = useAnalysis();
  const s = data.stats;
  const errors = data.warnings.filter((w) => w.level === "error");
  const speakers = data.characters.filter((c) => c.lines > 0).slice(0, 10);
  const maxLines = Math.max(1, ...speakers.map((c) => c.lines));
  const longest = [...data.labels].sort((a, b) => b.words - a.words).slice(0, 8);
  const maxWords = Math.max(1, ...longest.map((l) => l.words));

  const rm = data.game.engine === "rpgmaker";
  const cards: [string, string, string?][] = rm
    ? [
        [fmt(s.words), t("palabras"), t("~{time} de lectura", { time: minutes(s.reading_minutes) })],
        [fmt(s.dialogue_lines), t("mensajes")],
        [fmt(s.menus), t("decisiones"), t("{n} opciones", { n: fmt(s.choices) })],
        [fmt(s.endings), t("finales")],
        [fmt(s.maps ?? 0), t("mapas")],
        [fmt(s.events ?? 0), t("páginas de eventos"), t("{n} eventos comunes", { n: fmt(s.common_events ?? 0) })],
        [fmt(s.characters), t("personajes que hablan")],
        [fmt(s.variables), t("interruptores y variables")],
      ]
    : [
    [fmt(s.words), t("palabras"), t("~{time} de lectura", { time: minutes(s.reading_minutes) })],
    [fmt(s.dialogue_lines), t("líneas de diálogo")],
    [fmt(s.menus), t("decisiones"), t("{n} opciones", { n: fmt(s.choices) })],
    [fmt(s.endings), t("finales")],
    [fmt(s.labels), t("labels (escenas)")],
    [fmt(s.characters), t("personajes que hablan")],
    [fmt(s.variables), t("variables")],
    [
      fmt(s.files_rpy + s.files_compiled),
      t("scripts"),
      s.files_compiled ? t("{n} compilados (.rpyc)", { n: fmt(s.files_compiled) }) : s.archives ? `${s.archives} .rpa` : undefined,
    ],
      ];

  return (
    <div className="page">
      <header className="page-head">
        <h1>{data.game.name}</h1>
        <p className="muted">
          {data.game.version && <>{t("Versión")} {data.game.version} · </>}
          {rm && <>RPG Maker {data.game.engine_version} · </>}
          {!rm && data.game.renpy_version && <>Ren'Py {data.game.renpy_version} · </>}
          <span title={data.game.origin}>{data.game.origin}</span> · {t("analizado el")}{" "}
          {new Date(data.game.analyzed_at).toLocaleString(locale())}
        </p>
      </header>

      {errors.map((w, i) => (
        <div key={i} className="banner err">
          {tServer(w.message)}
        </div>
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
          <h2>
            {t("Quién habla más")} <a className="more" href={link("personajes")}>{t("ver todos")} →</a>
          </h2>
          {speakers.map((c) => (
            <div key={c.id} className="bar-row">
              <span className="bar-name">
                <CharName id={c.id} />
              </span>
              <div className="bar">
                <div style={{ width: `${(100 * c.lines) / maxLines}%`, background: c.color }} />
              </div>
              <span className="bar-v">{fmt(c.lines)}</span>
            </div>
          ))}
          {speakers.length === 0 && <p className="muted">{t("Sin diálogos.")}</p>}
        </section>

        <section className="card">
          <h2>
            {t("Finales")} <a className="more" href={link("rutas")}>{t("ver rutas")} →</a>
          </h2>
          <ul className="plain">
            {data.endings.map((e) => (
              <li key={e.node}>
                🏁 <LabelLink name={e.label} /> <span className="muted small">({tServer(e.reason)})</span>
                {!e.reachable && <span className="pill dim">{t("inalcanzable")}</span>}
                {e.reachable && e.sim_routes === 0 && data.routes?.complete && (
                  <span className="pill dim" title={t("Ninguna combinación de decisiones llega a este final")}>
                    {t("sin ruta")}
                  </span>
                )}
              </li>
            ))}
          </ul>
          {data.endings.length === 0 && <p className="muted">{t("No se detectaron finales.")}</p>}
        </section>

        {data.translations.length > 0 && (
          <section className="card">
            <h2>{t("Idiomas")}</h2>
            {data.translations.map((tr) => (
              <div key={tr.lang} className="bar-row">
                <span className="bar-name">{tr.lang}</span>
                <div className="bar">
                  <div style={{ width: `${Math.min(100, tr.coverage * 100)}%` }} />
                </div>
                <span className="bar-v" title={t("{d} diálogos, {s} textos de interfaz, {f} archivos", { d: fmt(tr.dialogue), s: fmt(tr.strings), f: tr.files })}>
                  {Math.round(tr.coverage * 100)}%
                </span>
              </div>
            ))}
            <p className="muted small">{t("Porcentaje de diálogos del guion que tienen traducción (carpeta tl/).")}</p>
          </section>
        )}

        <section className="card">
          <h2>{rm ? t("Eventos con más texto") : t("Escenas más largas")}</h2>
          {longest.map((l) => (
            <div key={l.name} className="bar-row">
              <span className="bar-name">
                <LabelLink name={l.name} />
              </span>
              <div className="bar">
                <div style={{ width: `${(100 * l.words) / maxWords}%` }} />
              </div>
              <span className="bar-v">{fmt(l.words)}</span>
            </div>
          ))}
        </section>

        <section className="card">
          <h2>{t("Archivos")}</h2>
          <table className="table compact">
            <thead>
              <tr>
                <th>{t("Archivo")}</th>
                <th className="num">{rm ? t("Eventos") : t("Labels")}</th>
                <th className="num">{t("Diálogos")}</th>
                <th className="num">{t("Palabras")}</th>
                <th className="num">{t("Tamaño")}</th>
              </tr>
            </thead>
            <tbody>
              {data.files.map((f) => (
                <tr key={f.path}>
                  <td>
                    {f.title && <strong>{f.title} </strong>}
                    <code>{f.path}</code>
                    {f.compiled && <span className="pill">{t("compilado")}</span>}
                    {f.archive && (
                      <span className="pill" title={t("Dentro de {a}", { a: f.archive })}>
                        {f.archive}
                      </span>
                    )}
                  </td>
                  <td className="num">{f.labels}</td>
                  <td className="num">{fmt(f.lines_dialogue)}</td>
                  <td className="num">{fmt(f.words)}</td>
                  <td className="num">{bytes(f.size)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
