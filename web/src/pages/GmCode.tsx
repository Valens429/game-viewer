// GameMaker: Código. Lista de bloques de código (eventos de objetos, scripts, código de rooms) y el código del
// elegido: el .gml tal cual en un proyecto, o el reconstruido a partir del bytecode en un juego compilado.
import { Fragment, useEffect, useMemo, useState, type ReactElement } from "react";
import { t } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import type { GmCode, GmCodeEntry } from "../types";
import { fmt } from "../util";

const LIMIT = 400;
const GROUPS: [GmCodeEntry["kind"], string][] = [
  ["object", "Objetos"],
  ["script", "Scripts"],
  ["room", "Rooms"],
  ["timeline", "Timelines"],
  ["other", "Otros"],
];

const lists = new Map<string, Promise<{ entries: GmCodeEntry[]; error: string | null }>>();
function loadList(aid: string) {
  let p = lists.get(aid);
  if (!p) {
    p = fetch(`/api/analyses/${aid}/gmcode`).then(async (r) => {
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail ?? r.statusText);
      return body;
    });
    p.catch(() => lists.delete(aid));
    lists.set(aid, p);
  }
  return p;
}

export function codeLabel(e: GmCodeEntry) {
  return e.event ? `${e.owner} · ${e.event}` : e.owner;
}

export default function GmCodePage({ name }: { name: string | null }) {
  const { aid, link, assetUrl } = useAnalysis();
  const [entries, setEntries] = useState<GmCodeEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const canPreview = assetUrl("x") !== null;

  useEffect(() => {
    if (!canPreview) return;
    loadList(aid).then(
      (r) => {
        setEntries(r.entries);
        if (r.error) setError(r.error);
      },
      (e: Error) => setError(e.message),
    );
  }, [aid, canPreview]);

  const current = name ?? entries?.[0]?.name ?? null;
  const filtered = useMemo(() => {
    if (!entries) return [];
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return entries.filter((e) => {
      const hay = `${e.owner} ${e.event} ${e.name}`.toLowerCase();
      return words.every((w) => hay.includes(w));
    });
  }, [entries, q]);

  if (!canPreview)
    return (
      <div className="page">
        <Empty>{t("El código solo se puede ver con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}</Empty>
      </div>
    );

  const shown = filtered.slice(0, LIMIT);
  return (
    <div className="gm-world">
      <aside className="gm-world-list gm-code-list">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar objeto, evento o script…")} />
        {entries === null && !error && <p className="muted small pad">{t("Cargando…")}</p>}
        <ol>
          {GROUPS.map(([kind, title]) => {
            const items = shown.filter((e) => e.kind === kind);
            if (!items.length) return null;
            let lastOwner = "";
            return (
              <Fragment key={kind}>
                <li className="gm-code-group">{t(title)}</li>
                {items.map((e) => {
                  const head = kind === "object" || kind === "room" ? e.owner !== lastOwner : false;
                  lastOwner = e.owner;
                  return (
                    <Fragment key={e.name}>
                      {head && <li className="gm-code-owner"><code>{e.owner}</code></li>}
                      <li>
                        <a className={(e.name === current ? "active " : "") + (head || kind === "object" || kind === "room" ? "sub" : "")} href={link("codigo", e.name)} title={e.name}>
                          <code>{kind === "object" || kind === "room" ? e.event || e.owner : e.owner}</code>
                        </a>
                      </li>
                    </Fragment>
                  );
                })}
              </Fragment>
            );
          })}
        </ol>
        {filtered.length > LIMIT && (
          <p className="muted small pad">{t("{n} más: escribí algo en la búsqueda para encontrarlos.", { n: fmt(filtered.length - LIMIT) })}</p>
        )}
      </aside>
      <section className="gm-world-main">
        {error && entries?.length === 0 ? (
          <Empty>{t("No se pudo leer el código del juego: {e}", { e: error })}</Empty>
        ) : entries && entries.length === 0 ? (
          <Empty>{t("El juego no trae código GML (por ejemplo, porque se compiló con YYC).")}</Empty>
        ) : current ? (
          <CodeView key={`${aid}/${current}`} name={current} />
        ) : null}
      </section>
    </div>
  );
}

function CodeView({ name }: { name: string }) {
  const { aid } = useAnalysis();
  const [code, setCode] = useState<GmCode | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`/api/analyses/${aid}/gmcode?name=${encodeURIComponent(name)}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as GmCode;
      })
      .then(setCode, (e: Error) => setError(e.message));
  }, [aid, name]);

  if (error) return <p className="err">{error}</p>;
  if (!code) return <p className="muted">{t("Cargando…")}</p>;
  const lines = code.text.replace(/\n$/, "").split("\n");
  return (
    <div className="gm-code">
      <header className="gm-room-head">
        <h2>
          <code>{codeLabel(code)}</code>
        </h2>
        <span className={"pill " + (code.source === "project" ? "ok" : "")}>
          {code.source === "project" ? t("archivo .gml del proyecto") : t("reconstruido del bytecode")}
        </span>
        <span className="muted small">{code.file ?? code.name} · {t("{n} líneas", { n: fmt(lines.length) })}</span>
      </header>
      {code.unresolved > 0 && (
        <p className="muted small">
          {t("{n} saltos no se pudieron convertir en if/while/switch: quedan como comentarios `salta a …`.", { n: code.unresolved })}
        </p>
      )}
      {code.warnings.length > 0 && (
        <ul className="gm-code-warn small">
          {code.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      <pre className="gm-code-text">
        {lines.map((l, i) => (
          <div key={i} className="gm-line">
            <span className="no">{i + 1}</span>
            <span>{highlight(l)}</span>
          </div>
        ))}
      </pre>
    </div>
  );
}

const KEYWORDS = new Set(
  "var globalvar static if then else while do until for repeat with switch case default break continue exit return function constructor new delete enum try catch finally throw and or xor not div mod true false undefined self other all noone global".split(" "),
);
const TOKEN = /(\/\/.*$|\/\*.*?\*\/|@?"(?:[^"\\]|\\.)*"?|'[^']*'?|\$"(?:[^"\\]|\\.)*"?|\b\d+(?:\.\d+)?\b|\$[0-9a-fA-F]+|#[0-9a-fA-F]{6}\b|[A-Za-z_][A-Za-z0-9_@]*)/g;

function highlight(line: string) {
  const out: (string | ReactElement)[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  TOKEN.lastIndex = 0;
  let k = 0;
  while ((m = TOKEN.exec(line))) {
    if (m.index > last) out.push(line.slice(last, m.index));
    const tok = m[0];
    let cls = "";
    if (tok.startsWith("//") || tok.startsWith("/*")) cls = "c";
    else if (/^[@$]?["']/.test(tok)) cls = "s";
    else if (/^[\d$#]/.test(tok)) cls = "n";
    else if (KEYWORDS.has(tok)) cls = "k";
    else if (line.slice(TOKEN.lastIndex).trimStart().startsWith("(")) cls = "f";
    out.push(cls ? <span key={k++} className={"tk-" + cls}>{tok}</span> : tok);
    last = TOKEN.lastIndex;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}
