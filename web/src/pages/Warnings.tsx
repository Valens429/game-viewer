import { t, tServer } from "../i18n";
import { useState } from "react";
import { Empty } from "../components";
import { useAnalysis } from "../store";

const LEVEL: Record<string, { icon: string; name: string }> = {
  error: { icon: "⛔", name: "Importantes" },
  warning: { icon: "⚠", name: "Avisos" },
  info: { icon: "ℹ", name: "Información" },
}; // los nombres se traducen al mostrarlos

export default function Warnings() {
  const { data } = useAnalysis();
  const [level, setLevel] = useState("");
  const list = data.warnings.filter((w) => !level || w.level === level);
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("Avisos del análisis")}</h1>
        <p className="muted">{t("Cosas que el analizador no pudo entender del todo o que conviene revisar.")}</p>
      </header>
      <div className="toolbar">
        <select value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="">{t("Todos")} ({data.warnings.length})</option>
          {Object.entries(LEVEL).map(([k, v]) => (
            <option key={k} value={k}>
              {t(v.name)} ({data.warnings.filter((w) => w.level === k).length})
            </option>
          ))}
        </select>
      </div>
      {list.length === 0 && <Empty>{t("Sin avisos.")} 🎉</Empty>}
      <ul className="warn-list">
        {list.map((w, i) => (
          <li key={i} className={`w-${w.level}`}>
            <span className="w-icon">{LEVEL[w.level]?.icon}</span>
            <div>
              {tServer(w.message)}
              {w.file && (
                <div className="small muted">
                  {w.file}
                  {w.line ? `:${w.line}` : ""}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
