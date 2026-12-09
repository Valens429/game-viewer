import { t, tServer } from "../i18n";
import { Fragment, useMemo, useState } from "react";
import { Empty, LabelLink } from "../components";
import { useAnalysis } from "../store";
import type { VarLoc } from "../types";
import { norm, stripTags } from "../util";

// los nombres se traducen al mostrarlos
const KIND: Record<string, string> = {
  default: "default",
  define: "constante",
  persistent: "persistente",
  implicit: "sin default",
};

// RPG Maker: el tipo sale del prefijo del nombre (s3_…, v1_…, ss_m1_e3_A, item2_…)
const RM_KIND: [RegExp, string][] = [
  [/^ss_/, "interruptor local"],
  [/^s\d/, "interruptor"],
  [/^v\d/, "variable"],
  [/^item\d/, "ítem"],
  [/^armadura\d/, "armadura"],
  [/^arma\d/, "arma"],
  [/^grupo\d/, "en el grupo"],
  [/^oro$/, "oro"],
];
function rmKind(name: string): string {
  return RM_KIND.find(([rx]) => rx.test(name))?.[1] ?? "otro";
}

export default function Variables({ selected }: { selected: string | null }) {
  const { data, go } = useAnalysis();
  const rm = data.game.engine === "rpgmaker";
  const kindOf = (v: { name: string; kind: string }) => (rm ? rmKind(v.name) : v.kind);
  const kinds: Record<string, string> = rm ? Object.fromEntries([...RM_KIND.map(([, k]) => [k, k]), ["otro", "otro"]]) : KIND;
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");

  const list = useMemo(() => {
    const nq = norm(q.trim());
    return data.variables.filter((v) => (!kind || kindOf(v) === kind) && (!nq || norm(v.name).includes(nq) || norm(v.title ?? "").includes(nq)));
  }, [data, q, kind]);

  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("Variables")}</h1>
        <p className="muted">
          {t("Puntos de afecto, flags y estado del juego: dónde se modifican y dónde se consultan. Hacé clic en una fila para ver el detalle.")}
        </p>
      </header>
      <div className="toolbar">
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar variable…")} />
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">{t("Todos los tipos")}</option>
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {t(v)}
            </option>
          ))}
        </select>
        <span className="muted small">{t("{n} variables", { n: list.length })}</span>
      </div>
      {list.length === 0 && <Empty>{t("No hay variables que coincidan.")}</Empty>}
      {list.length > 0 && (
        <table className="table vars">
          <thead>
            <tr>
              <th>{t("Variable")}</th>
              <th>{t("Tipo")}</th>
              <th>{t("Valor inicial")}</th>
              <th className="num">{t("Se modifica")}</th>
              <th className="num">{t("Se consulta")}</th>
            </tr>
          </thead>
          <tbody>
            {list.map((v) => (
              <Fragment key={v.name}>
                <tr className={`clickable ${selected === v.name ? "open" : ""}`} onClick={() => go("variables", selected === v.name ? null : v.name)}>
                  <td>
                    <code>{v.name}</code>
                    {rm && v.title && <div className="small muted">{v.title}</div>}
                  </td>
                  <td>
                    <span className={`pill k-${rm ? "default" : v.kind}`}>{t(kinds[kindOf(v)] ?? kindOf(v))}</span>
                  </td>
                  <td>{v.default != null ? <code>{v.default}</code> : <span className="muted">—</span>}</td>
                  <td className="num">{v.writes.length}</td>
                  <td className="num">{v.reads.length}</td>
                </tr>
                {selected === v.name && (
                  <tr className="detail">
                    <td colSpan={5}>
                      <div className="two-col">
                        <LocList title={t("Dónde se modifica")} items={v.writes} />
                        <LocList title={t("Dónde se consulta")} items={v.reads} />
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function LocList({ title, items }: { title: string; items: VarLoc[] }) {
  const { menus } = useAnalysis();
  return (
    <div>
      <h4>{title}</h4>
      {items.length === 0 && <p className="muted small">{t("En ningún lado.")}</p>}
      <ul className="locs">
        {items.slice(0, 300).map((w, i) => {
          let choice: string | null = null;
          if (w.choice_id) {
            const [mid, idx] = w.choice_id.split("#");
            choice = menus.get(mid)?.choices[Number(idx)]?.text ?? null;
          }
          return (
            <li key={i}>
              <LabelLink name={w.label} line={w.line} /> <code>{w.expr}</code>
              {w.via && w.via !== "condición" && <span className="muted small"> ({tServer(w.via)})</span>}
              {choice && <div className="small muted">{t("al elegir")} “{stripTags(choice)}”</div>}
            </li>
          );
        })}
      </ul>
      {items.length > 300 && <p className="muted small">{t("y {n} más", { n: items.length - 300 })}</p>}
    </div>
  );
}
