import { t, tServer } from "../i18n";
import { useState } from "react";
import { Empty, LabelLink } from "../components";
import { labelTitle, useAnalysis } from "../store";
import type { RouteStep } from "../types";
import { fmt, stripTags } from "../util";

/** Rutas: qué decisiones llevan a cada final, según la simulación del guion. */
export default function Routes({ selected }: { selected: string | null }) {
  const ctx = useAnalysis();
  const { data, link } = ctx;
  const r = data.routes;
  if (!r)
    return (
      <div className="page">
        <header className="page-head">
          <h1>{t("Rutas")}</h1>
        </header>
        <Empty>{t("Este análisis no tiene simulación de rutas (se hizo con una versión anterior). Volvé a analizar el juego.")}</Empty>
      </div>
    );

  const sim = new Map(r.endings.map((e) => [e.label, e]));
  // Los finales detectados por el análisis estático, más los que encontró la simulación.
  const labels = [...new Set([...data.endings.map((e) => e.label), ...r.endings.map((e) => e.label)])];
  const reached = labels.filter((l) => sim.has(l));
  const never = labels.filter((l) => !sim.has(l));

  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("Rutas")}</h1>
        <p className="muted">
          {t("Se recorrió el guion desde")} <code>{r.entry ?? "start"}</code>{" "}
          {t("probando cada opción y siguiendo las variables. Para cada final, el camino más corto y qué hay que elegir.")}
        </p>
      </header>

      <section className={`card sim-status ${r.complete ? "ok" : "partial"}`}>
        <strong>{r.complete ? t("✓ Exploración completa") : t("⚠ Exploración parcial")}</strong>
        <span className="muted small">
          {" "}
          · {t("{n} pasos", { n: fmt(r.steps) })} · {t("{n} estados", { n: fmt(r.states) })} · {t("{a} de {b} finales alcanzados", { a: reached.length, b: labels.length })}
          {r.reason && ` · ${tServer(r.reason)}`}
        </span>
        {!r.complete && (
          <p className="small muted">
            {r.reason?.includes("pantallas propias")
              ? t("Este juego avanza con pantallas y acciones propias (por ejemplo, point-and-click) que no se pueden seguir sin ejecutarlo: los finales listados salen del análisis del guion, pero no se pudo calcular qué elegir para llegar a cada uno.")
              : t("El juego es demasiado grande para recorrerlo entero: los finales y caminos que se muestran existen, pero puede haber más.")}
          </p>
        )}
      </section>

      {reached.length === 0 && <Empty>{t("La simulación no llegó a ningún final.")}</Empty>}
      {reached.map((l) => (
        <EndingCard key={l} label={l} open={selected === l || reached.length <= 3} />
      ))}

      {never.length > 0 && (
        <section className="card">
          <h2>
            {r.complete ? t("Finales que nunca se alcanzan") : t("Finales a los que la simulación no llegó")} ({never.length})
          </h2>
          <p className="muted small">
            {r.complete
              ? t("Existen en el guion pero ninguna combinación de decisiones llega a ellos (o dependen de algo que no se pudo simular).")
              : t("La exploración quedó a medias: estos finales existen, pero la simulación no alcanzó a recorrer el camino hasta ellos.")}
          </p>
          <div className="chips">
            {never.map((l) => (
              <a key={l} className="chip" href={link("guion", l)}>
                🏁 {l}
              </a>
            ))}
          </div>
        </section>
      )}

      {r.dead_ends.length > 0 && (
        <section className="card">
          <h2>{t("Callejones sin salida")} ({r.dead_ends.length})</h2>
          <p className="muted small">{t("Puntos donde la simulación no pudo seguir.")}</p>
          <table className="table">
            <tbody>
              {r.dead_ends.slice(0, 200).map((d, i) => (
                <tr key={i}>
                  <td>{d.label ? <LabelLink name={d.label} line={d.line} /> : "?"}</td>
                  <td className="small">{tServer(d.reason)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

function EndingCard({ label, open: initial }: { label: string; open: boolean }) {
  const ctx = useAnalysis();
  const { data, link } = ctx;
  const e = data.routes!.endings.find((x) => x.label === label)!;
  const [open, setOpen] = useState(initial);
  const [more, setMore] = useState(false);
  const best = e.examples[0];
  return (
    <section className="card ending-card" id={`ending-${label}`}>
      <button className="ending-head" onClick={() => setOpen(!open)}>
        <span className="caret">{open ? "▾" : "▸"}</span>
        <h2>🏁 {labelTitle(ctx, label)}</h2>
        <span className="muted small">
          {e.min_choices === 0
            ? t("sin decisiones")
            : e.min_choices === 1
              ? t("mínimo 1 decisión")
              : t("mínimo {n} decisiones", { n: e.min_choices })}{" "}
          · {e.count === 1 ? t("1 camino") : t("{n} caminos", { n: fmt(e.count) })}
        </span>
        <a className="btn ghost small right" href={link("guion", label)} onClick={(ev) => ev.stopPropagation()}>
          {t("Leer")}
        </a>
      </button>
      {open && best && (
        <div className="ending-body">
          <RouteSteps steps={best.steps} />
          <Vars vars={best.vars} />
          {e.examples.length > 1 && (
            <>
              <button className="link" onClick={() => setMore(!more)}>
                {more ? t("Ocultar otros caminos") : e.examples.length === 2 ? t("Ver otro camino") : t("Ver otros {n} caminos", { n: e.examples.length - 1 })}
              </button>
              {more &&
                e.examples.slice(1).map((ex, i) => (
                  <div key={i} className="alt-route">
                    <RouteSteps steps={ex.steps} />
                    <Vars vars={ex.vars} />
                  </div>
                ))}
            </>
          )}
        </div>
      )}
    </section>
  );
}

function RouteSteps({ steps }: { steps: RouteStep[] }) {
  const ctx = useAnalysis();
  const { menus, link } = ctx;
  if (steps.length === 0) return <p className="muted small">{t("Se llega sin tomar ninguna decisión.")}</p>;
  return (
    <ol className="route">
      {steps.map((s, i) => {
        if (s.t === "choice") {
          const m = menus.get(s.menu);
          return (
            <li key={i} className="step choice">
              <a href={link("guion", m ? `${m.label}:${m.line}` : s.label)}>
                <span className="muted small">{labelTitle(ctx, s.label)}</span> ◆ <b>{stripTags(s.text)}</b>
              </a>
              {s.assumed && <span className="muted small"> ({t("suponiendo")} {s.assumed})</span>}
            </li>
          );
        }
        if (s.t === "assume")
          return (
            <li key={i} className="step assume">
              <span className="muted small">{labelTitle(ctx, s.label)}</span> {t("suponiendo que")} <code>{s.cond}</code> {t("es")}{" "}
              <b>{s.value ? t("verdadero") : t("falso")}</b>
            </li>
          );
        return (
          <li key={i} className="step screen">
            <span className="muted small">{labelTitle(ctx, s.label)}</span> ▦ {t("en la pantalla")} <code>{s.screen}</code> {t("ir a")}{" "}
            <LabelLink name={s.target} />
          </li>
        );
      })}
    </ol>
  );
}

function Vars({ vars }: { vars: Record<string, unknown> }) {
  const entries = Object.entries(vars);
  if (entries.length === 0) return null;
  return (
    <div className="chips route-vars">
      <span className="muted small">{t("Al final:")}</span>
      {entries.map(([k, v]) => (
        <code key={k} className="chip">
          {k} = {typeof v === "string" ? v : JSON.stringify(v)}
        </code>
      ))}
    </div>
  );
}
