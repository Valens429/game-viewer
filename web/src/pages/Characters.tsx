import { t } from "../i18n";
import { useMemo, useState } from "react";
import { Empty, LabelLink } from "../components";
import { useAnalysis } from "../store";
import type { BodyNode, Character } from "../types";
import { CharFace, useRenpyFace } from "../charface";
import { fmt, stripTags } from "../util";

/** RPG Maker: el rostro que más usa cada personaje (de los mensajes del guion). */
function useFaces(): Map<string, string> {
  const { data } = useAnalysis();
  return useMemo(() => {
    const count = new Map<string, Map<string, number>>();
    const walk = (nodes: BodyNode[]) => {
      for (const n of nodes) {
        if (n.t === "say" && n.face) {
          const m = count.get(n.who) ?? new Map<string, number>();
          m.set(n.face, (m.get(n.face) ?? 0) + 1);
          count.set(n.who, m);
        } else if (n.t === "if") n.branches.forEach((b) => walk(b.body));
        else if (n.t === "menu") n.choices.forEach((c) => walk(c.body));
      }
    };
    data.labels.forEach((l) => walk(l.body));
    const out = new Map<string, string>();
    count.forEach((m, who) => out.set(who, [...m.entries()].sort((a, b) => b[1] - a[1])[0][0]));
    return out;
  }, [data]);
}

/** Ren'Py: cara por imagen lateral o recorte del sprite; si no hay ninguna, la inicial. */
function RenpyAvatar({ c, size = 40 }: { c: Character; size?: number }) {
  const face = useRenpyFace(c);
  if (face) return <CharFace c={c} size={size} />;
  return <Avatar color={c.color} name={c.name} size={size} />;
}

function Avatar({ face, color, name, size }: { face?: string; color: string; name: string; size?: number }) {
  const { assetUrl } = useAnalysis();
  const [file, idx] = (face ?? "").split("#");
  const src = face ? assetUrl(file) : null;
  if (src) {
    const i = Number(idx) || 0;
    const style =
      idx === undefined
        ? { backgroundImage: `url("${src}")`, backgroundSize: "contain" }
        : { backgroundImage: `url("${src}")`, backgroundSize: "400% 200%", backgroundPosition: `${((i % 4) / 3) * 100}% ${Math.floor(i / 4) * 100}%` };
    return <div className="char-avatar face" style={{ ...style, borderColor: color, ...(size ? { width: size, height: size } : {}) }} />;
  }
  return (
    <div className="char-avatar" style={{ background: color, ...(size ? { width: size, height: size, fontSize: size * 0.42 } : {}) }}>
      {(name || "?").replace(/[^\p{L}\p{N}]/gu, "").slice(0, 1).toUpperCase() || "?"}
    </div>
  );
}

export default function Characters({ selected }: { selected: string | null }) {
  const { data, link, chars } = useAnalysis();
  const faces = useFaces();
  const rm = data.game.engine === "rpgmaker";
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
            {rm ? (
              t("{n} personajes con diálogo: los actores de la base de datos y los nombres que aparecen en los mensajes.", { n: data.stats.characters })
            ) : (
              <>
                {t("{n} personajes con diálogo. Los que no tienen", { n: data.stats.characters })} <code>define</code> {t("aparecen como “sin definir”.")}
              </>
            )}
          </p>
        </header>
        <label className="check">
          <input type="checkbox" checked={showSilent} onChange={(e) => setShowSilent(e.target.checked)} />{" "}
          {rm ? t("Mostrar actores que nunca hablan") : t("Mostrar personajes definidos que nunca hablan")}
        </label>
        <div className="char-grid">
          {list.map((c) => (
            <a key={c.id} href={link("personajes", c.id)} className={`char-card ${selected === c.id ? "active" : ""}`}>
              {rm ? <Avatar face={faces.get(c.id)} color={c.color} name={c.name} /> : <RenpyAvatar c={c} />}
              <div className="char-info">
                <strong style={{ color: c.color }}>{c.name}</strong>
                <span className="small muted">
                  {rm ? (
                    c.id === "narrator" ? t("narración") : c.literal ? t("nombre en el mensaje") : t("actor {n}", { n: c.id.replace("actor", "") })
                  ) : (
                    <>
                      {c.literal ? t("nombre literal") : c.id === "narrator" ? t("narración") : <code>{c.id}</code>}
                      {!c.defined && ` · ${t("sin definir")}`}
                    </>
                  )}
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
  const faces = useFaces();
  const [limit, setLimit] = useState(100);
  const lines = useMemo(() => data.dialogue.filter((d) => d.who === id), [data, id]);
  return (
    <aside className="split-side card">
      <a className="icon-btn close" href={link("personajes")}>
        ✕
      </a>
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 8 }}>
        {data.game.engine === "rpgmaker" ? (
          <Avatar face={faces.get(c.id)} color={c.color} name={c.name} size={72} />
        ) : (
          <RenpyAvatar c={c} size={72} />
        )}
        <h2 style={{ color: c.color, margin: 0 }}>{c.name}</h2>
      </div>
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
