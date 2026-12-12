import { useEffect, useState } from "react";
import { api } from "../api";
import { t, tServer } from "../i18n";
import type { TranslationEntry } from "../types";

const toText = (terms: Record<string, string>) => Object.entries(terms).map(([a, b]) => `${a} = ${b}`).join("\n");

function parse(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const at = line.indexOf("=");
    if (at > 0) out[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return out;
}

/** Términos con traducción fija (los nombres de personajes suelen traducirse como ellos mismos). */
export default function TranslateGlossary({ aid, lang, entries }: { aid: string; lang: string; entries: TranslationEntry[] }) {
  const [text, setText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setNotice(null);
    api.glossary(aid, lang).then((g) => setText(toText(g.terms)), (e: Error) => setNotice(e.message));
  }, [aid, lang]);

  const addNames = () => {
    const terms = parse(text);
    for (const e of entries) if (e.kind === "nombre" && !e.source.includes("=") && !(e.source in terms)) terms[e.source] = e.source;
    setText(toText(terms));
    setNotice(null);
  };
  const save = () =>
    api.saveGlossary(aid, lang, parse(text)).then((g) => {
      setText(toText(g.terms));
      setNotice(t("Glosario guardado: {n} términos.", { n: Object.keys(g.terms).length }));
    }, (e: Error) => setNotice(e.message));

  return (
    <details className="card glossary">
      <summary>{t("Glosario y nombres fijos")}</summary>
      <p className="muted small">{t("Un término por línea: original = traducción. Se aplica a las traducciones automáticas nuevas.")}</p>
      <textarea aria-label={t("Glosario y nombres fijos")} rows={6} value={text} onChange={(e) => { setText(e.target.value); setNotice(null); }} placeholder={"Mara = Mara\nAcademia = Academy"} />
      <div className="toolbar">
        <button onClick={save}>{t("Guardar glosario")}</button>
        <button className="ghost" onClick={addNames}>
          {t("Agregar los nombres del juego")}
        </button>
        {notice && <span role="status" className="muted small">{tServer(notice)}</span>}
      </div>
    </details>
  );
}
