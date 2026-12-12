import { useEffect, useMemo, useRef, useState } from "react";
import { api, download } from "../api";
import { Empty } from "../components";
import { t, tServer } from "../i18n";
import { MoreMarker, useProgressive } from "../progressive";
import { useAnalysis } from "../store";
import TranslateAuto, { LANGS } from "./TranslateAuto";
import TranslateFont from "./TranslateFont";
import TranslateGlossary from "./TranslateGlossary";
import type { TranslationData, TranslationEntry } from "../types";
import { norm } from "../util";

// los nombres se traducen al mostrarlos
const KIND: Record<string, string> = { dialogo: "diálogo", opcion: "opción", nombre: "nombre", descripcion: "descripción", interfaz: "interfaz" };
const STATUS: Record<string, string> = { pendiente: "pendiente", traducida: "traducida", problema: "con problema" };

export default function Translate() {
  const { aid } = useAnalysis();
  const [data, setData] = useState<TranslationData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [lang, setLang] = useState("es");
  const file = useRef<HTMLInputElement | null>(null);

  const load = () => api.translation(aid, lang).then(setData, (e: Error) => setError(e.message));
  useEffect(() => {
    setData(null); // vuelve a armar la lista para el idioma elegido
    void load();
  }, [aid, lang]);

  const list = useMemo(() => {
    const nq = norm(q.trim());
    return (data?.entries ?? []).filter(
      (e) => (!kind || e.kind === kind) && (!status || e.status === status) && (!nq || norm(e.source).includes(nq) || norm(e.target).includes(nq)),
    );
    // `data` no está: una fila recién traducida no desaparece del filtro mientras se trabaja
  }, [data === null, q, kind, status]);
  const byId = useMemo(() => new Map((data?.entries ?? []).map((e) => [e.id, e])), [data]);
  const { count, more, sentinel } = useProgressive(list.length, 60, `${q}|${kind}|${status}`);

  if (error)
    return (
      <div className="page">
        <Empty>{error}</Empty>
      </div>
    );
  if (!data)
    return (
      <div className="center-msg">
        <div className="spinner" />
        <p>{t("Leyendo los textos del juego…")}</p>
      </div>
    );

  const done = data.entries.filter((e) => e.status === "traducida").length;
  const bad = data.entries.filter((e) => e.status === "problema").length;

  const save = (entry: TranslationEntry, target: string) => {
    if (target === entry.target) return;
    api.saveTranslation(aid, entry.id, target, lang).then(
      (saved) => setData((d) => d && { ...d, entries: d.entries.map((e) => (e.id === saved.id ? saved : e)) }),
      (e: Error) => setNotice(e.message),
    );
  };

  const fetchFile = (ext: string, name: string) =>
    download(`/api/analyses/${aid}/translation.${ext}?lang=${lang}`, name).catch((e: Error) => setNotice(e.message));

  const importCsv = async (f: File) => {
    try {
      const r = await api.importTranslation(aid, f, lang);
      await load();
      setNotice(t("Se importaron {n} traducciones ({bad} con problemas, {unknown} que no son de este juego).", { n: r.imported, bad: r.problems, unknown: r.unknown }));
    } catch (e) {
      setNotice((e as Error).message);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("Traducir")}</h1>
        <p className="muted">
          {t("{done} de {total} textos traducidos · {bad} con problemas. El juego original no se modifica.", { done, total: data.entries.length, bad })}
        </p>
      </header>
      <div className="toolbar">
        <label>
          {t("Traducir al")}
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            {Object.entries(LANGS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      <TranslateGlossary aid={aid} lang={lang} entries={data.entries} />
      <TranslateAuto aid={aid} lang={lang} entries={data.entries} onProgress={() => void load()} />
      {data.warnings.map((w) => (
        <p key={w} className="muted small">
          ! {tServer(w)}
        </p>
      ))}
      <TranslateFont aid={aid} lang={lang} done={done} />
      <div className="toolbar">
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar texto…")} />
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">{t("Todos los tipos")}</option>
          {Object.entries(KIND).map(([k, v]) => (
            <option key={k} value={k}>
              {t(v)}
            </option>
          ))}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t("Todos los estados")}</option>
          {Object.entries(STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {t(v)}
            </option>
          ))}
        </select>
        <button className="ghost" onClick={() => fetchFile("csv", `traduccion-${aid}.csv`)}>
          ⤓ {t("Exportar CSV")}
        </button>
        {done > 0 ? (
          <button onClick={() => fetchFile("zip", `traduccion-${lang}.zip`)}>
            ⤓ {t("Parche para jugar")}
          </button>
        ) : (
          <button disabled title={t("Primero traducí algún texto")}>
            ⤓ {t("Parche para jugar")}
          </button>
        )}
        <button className="ghost" onClick={() => file.current?.click()}>
          ⤒ {t("Importar CSV")}
        </button>
        <input
          ref={file}
          type="file"
          accept=".csv,text/csv"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void importCsv(f);
          }}
        />
      </div>
      {notice && <p role="status">{tServer(notice)}</p>}
      {list.length === 0 && <Empty>{t("No hay textos que coincidan.")}</Empty>}
      {list.length > 0 && (
        <table className="table translate-table">
          <thead>
            <tr>
              <th>{t("Original")}</th>
              <th>{t("Traducción")}</th>
            </tr>
          </thead>
          <tbody>
            {list.slice(0, count).map((row) => {
              const e = byId.get(row.id) ?? row;
              return (
                <tr key={e.id}>
                  <td>
                    <div className="tr-source">{e.source}</div>
                    <div className="muted small">
                      {t(KIND[e.kind] ?? e.kind)}
                      {e.speaker && ` · ${e.speaker}`} · {e.file}
                      {e.count > 1 && ` · ×${e.count}`}
                    </div>
                  </td>
                  <td>
                    <textarea
                      key={e.target}
                      aria-label={t("Traducción")}
                      defaultValue={e.target}
                      rows={Math.min(8, e.source.split("\n").length + Math.floor(e.source.length / 70))}
                      onBlur={(ev) => save(e, ev.target.value)}
                    />
                    {e.status !== "pendiente" && (
                      <div className={`small ${e.status === "problema" ? "err" : "muted"}`}>
                        {e.status === "problema" ? e.problems.map(tServer).join(" · ") : `✓ ${t("traducida")}`}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {more && <MoreMarker sentinel={sentinel} shown={count} total={list.length} label={t("{shown} de {total} textos")} />}
    </div>
  );
}
