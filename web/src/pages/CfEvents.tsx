// Clickteam Fusion: Eventos. Como el editor de eventos de Fusion: una fila por grupo de eventos, las condiciones a la izquierda
// y una ✕ en la columna del objeto al que le hace algo cada acción. No se ejecuta nada del juego.
import { useEffect, useMemo, useState } from "react";
import { t } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import type { CfEvents, CfEventsColumn } from "../types";

function Icon({ col, size = 22 }: { col: CfEventsColumn; size?: number }) {
  const { assetUrl } = useAnalysis();
  if (col.image) {
    return <img src={assetUrl(col.image) ?? ""} alt="" title={col.name} style={{ width: size, height: size, objectFit: "contain", imageRendering: "pixelated" }} />;
  }
  const glyph = col.kind === "sys" ? "⚙" : col.type === "texto" ? "abc" : col.type === "contador" ? "123" : "▫";
  return <span title={col.name} style={{ fontSize: 11, color: "var(--muted)" }}>{glyph}</span>;
}

export default function CfEventsPage({ frame }: { frame: string | null }) {
  const { data, link } = useAnalysis();
  const c = data.clickteam!;
  const [q, setQ] = useState("");
  const current = frame !== null && c.frames[Number(frame)] ? Number(frame) : 0;
  const list = c.frames.filter((f) => !q || f.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="gm-world">
      <aside className="gm-world-list">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar frame…")} />
        <ol>
          {list.map((f) => (
            <li key={f.index}>
              <a className={f.index === current ? "active" : ""} href={link("eventos", String(f.index))}>
                <span className="muted small">{f.index + 1}. </span>
                {f.name}
              </a>
            </li>
          ))}
        </ol>
      </aside>
      <div className="gm-world-main">{c.frames.length ? <EventsTable key={current} index={current} /> : <Empty>{t("El juego no tiene frames.")}</Empty>}</div>
    </div>
  );
}

function EventsTable({ index }: { index: number }) {
  const { aid } = useAnalysis();
  const [view, setView] = useState<CfEvents | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [texts, setTexts] = useState(false);

  useEffect(() => {
    fetch(`/api/analyses/${aid}/cfevents?index=${index}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as CfEvents;
      })
      .then(setView, (e: Error) => setError(e.message));
  }, [aid, index]);

  const cols = useMemo(() => new Map((view?.columns ?? []).map((c) => [c.key, c])), [view]);
  if (error) return <div className="banner err">{error}</div>;
  if (!view) return <Empty>{t("Cargando…")}</Empty>;
  if (!view.rows.length) return <Empty>{t("Este frame no tiene eventos.")}</Empty>;
  const cell: React.CSSProperties = { borderRight: "1px solid var(--line)", borderBottom: "1px solid var(--line)", padding: "3px 4px", textAlign: "center", verticalAlign: "middle" };
  return (
    <div className="gm-room">
      <div className="gm-room-head">
        <h2>{view.name}</h2>
        <span className="muted small">{view.rows.length} {t("grupos de eventos")}</span>
      </div>
      <div className="toolbar">
        <label className="check">
          <input type="checkbox" checked={texts} onChange={() => setTexts(!texts)} /> {t("Texto de las acciones")}
        </label>
        <span className="muted small">{t("Una fila es un grupo de eventos: las condiciones a la izquierda y, en la columna de cada objeto, una ✕ por cada acción que le hace.")}</span>
      </div>
      <div style={{ overflow: "auto", maxHeight: "calc(100vh - 220px)" }}>
        <table style={{ borderCollapse: "collapse", fontSize: 13 }}>
          <thead style={{ position: "sticky", top: 0, background: "var(--bg-2, #1b1f29)", zIndex: 1 }}>
            <tr>
              <th style={{ ...cell, minWidth: 280, textAlign: "left" }}>{t("Eventos")}</th>
              {view.columns.map((col) => (
                <th key={col.key} style={{ ...cell, minWidth: 34, maxWidth: texts ? 180 : 40 }}>
                  <Icon col={col} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.rows.map((r) => (
              <tr key={r.n}>
                <td style={{ ...cell, textAlign: "left" }}>
                  <span className="muted small" style={{ marginRight: 8 }}>{r.n}</span>
                  {r.conditions.map((cd, i) => (
                    <div key={i} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {cols.get(cd.col) && <Icon col={cols.get(cd.col)!} size={16} />}
                      <span>{cd.text}</span>
                    </div>
                  ))}
                </td>
                {view.columns.map((col) => {
                  const acts = r.actions.filter((a) => a.col === col.key);
                  return (
                    <td key={col.key} style={cell} title={acts.map((a) => a.text).join("\n")}>
                      {acts.length > 0 && <span style={{ color: "#b6c83a", fontWeight: 700 }}>{acts.map(() => "✕").join(" ")}</span>}
                      {texts && acts.map((a, i) => <div key={i} className="muted small" style={{ whiteSpace: "normal", textAlign: "left" }}>{a.text}</div>)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
