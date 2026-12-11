import { t } from "../i18n";
import { useMemo, useState } from "react";
import { CharName, Cond, Empty, LabelLink, NodeLink, SrcRef } from "../components";
import { useAnalysis } from "../store";
import { fmt, norm, stripTags } from "../util";

export default function Decisions() {
  const { data, link } = useAnalysis();
  const hasRoutes = !!data.routes;
  const [q, setQ] = useState("");
  const [onlyEffects, setOnlyEffects] = useState(false);

  const menus = useMemo(() => {
    const nq = norm(q.trim());
    // primero las que se alcanzan desde el inicio (los menús de debug quedan al final)
    const unreach = new Set(data.labels.filter((l) => l.flags.unreachable).map((l) => l.name));
    const ordered = [...data.menus].sort((a, b) => Number(unreach.has(a.label)) - Number(unreach.has(b.label)));
    return ordered.filter((m) => {
      if (m.kind === "map") return false; // "explorar el mapa" (RPG Maker) no es una decisión del guion
      if (onlyEffects && !m.choices.some((c) => c.effects.length || c.condition)) return false;
      if (!nq) return true;
      return (
        norm(m.label).includes(nq) ||
        (m.caption && norm(m.caption.text).includes(nq)) ||
        m.choices.some((c) => norm(c.text).includes(nq) || c.effects.some((e) => norm(e).includes(nq)))
      );
    });
  }, [data, q, onlyEffects]);

  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("Decisiones")}</h1>
        <p className="muted">
          {t("{m} menús con {c} opciones en total. Cada opción muestra su condición (cuándo aparece), sus efectos sobre variables y a dónde lleva.", { m: fmt(data.stats.menus), c: fmt(data.stats.choices) })}
        </p>
      </header>
      <div className="toolbar">
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar en opciones, labels o efectos…")} />
        <label className="check">
          <input type="checkbox" checked={onlyEffects} onChange={(e) => setOnlyEffects(e.target.checked)} />{" "}
          {t("Solo con condiciones o efectos")}
        </label>
        <span className="muted small">{t("{n} menús", { n: menus.length })}</span>
      </div>
      {menus.length === 0 && <Empty>{t("No hay decisiones que coincidan.")}</Empty>}
      {menus.map((m) => (
        <section key={m.id} className="card menu-card">
          <div className="menu-card-head">
            <span className="diamond">◆</span>
            <div>
              {m.caption ? (
                <div>
                  {m.caption.who !== "narrator" && (
                    <>
                      <CharName id={m.caption.who} />:{" "}
                    </>
                  )}
                  “{stripTags(m.caption.text)}”
                </div>
              ) : (
                <div className="muted">{m.name ?? t("Decisión sin texto")}</div>
              )}
              <div className="small muted">
                {t("en")} <LabelLink name={m.label} line={m.line} /> · <SrcRef file={m.file} line={m.line} />
                {m.set_var && <> · set {m.set_var}</>}
              </div>
            </div>
          </div>
          <table className="table choices">
            <thead>
              <tr>
                <th>{t("Opción")}</th>
                <th>{t("Aparece si")}</th>
                <th>{t("Efectos")}</th>
                <th>{t("Lleva a")}</th>
                {hasRoutes && <th>{t("Finales posibles")}</th>}
              </tr>
            </thead>
            <tbody>
              {m.choices.map((c) => (
                <tr key={c.id}>
                  <td className="choice-text">{stripTags(c.text)}</td>
                  <td>{c.condition ? <Cond text={c.condition} prefix="" /> : <span className="muted">{t("siempre")}</span>}</td>
                  <td>
                    {c.effects.length ? (
                      c.effects.map((e, i) => (
                        <code key={i} className="effect">
                          {e}
                        </code>
                      ))
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td>
                    {c.targets.length === 0 && <span className="muted">—</span>}
                    {c.targets.map((tg, i) => (
                      <div key={i} className="target">
                        {tg.type === "continue" && <span className="muted small">{t("continúa")} → </span>}
                        {tg.type === "call" && <span className="muted small">{t("llama")} → </span>}
                        <NodeLink id={tg.target} />
                        {tg.conds
                          .filter((x) => x !== c.condition)
                          .map((x, j) => (
                            <Cond key={j} text={x} />
                          ))}
                      </div>
                    ))}
                  </td>
                  {hasRoutes && (
                    <td>
                      {c.offered === false && c.menu_reached ? (
                        <span className="pill dim" title={t("La condición nunca se cumple en ninguna partida simulada")}>
                          {t("nunca aparece")}
                        </span>
                      ) : c.offered === false ? (
                        <span className="muted small">{t("menú no alcanzado")}</span>
                      ) : c.leads_to && c.leads_to.length > 0 ? (
                        <div className="chips">
                          {c.leads_to.map((l) => (
                            <a key={l} className="chip ending-chip" href={link("rutas", l)}>
                              🏁 {l}
                            </a>
                          ))}
                        </div>
                      ) : (
                        <span className="muted small">{t("ningún final")}</span>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}
