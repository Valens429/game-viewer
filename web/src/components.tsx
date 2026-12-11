import { t } from "./i18n";
import { createContext, useContext, useState, type ReactNode } from "react";

/** Si el guion muestra miniaturas de las imágenes (scene/show) y reproductores de audio. */
export const MediaCtx = createContext(false);
import { labelTitle, nodeLabel, nodeName, useAnalysis } from "./store";
import type { BodyNode, Flags } from "./types";
import { stripTags } from "./util";

/** `archivo:línea` de un bloque de código. En GameMaker el archivo es el bloque (`gml_Object_…`): se abre en Código. */
export function SrcRef({ file, line }: { file: string | null | undefined; line?: number | null }) {
  const { data, link } = useAnalysis();
  if (!file) return null;
  const text = line ? `${file}:${line}` : file;
  if (data.game.engine === "gamemaker" && file.startsWith("gml_"))
    return (
      <a className="src-ref" href={link("codigo", file)} title={t("Ver el código")}>
        {text}
      </a>
    );
  return <>{text}</>;
}

export function CharName({ id, plain }: { id: string | null; plain?: boolean }) {
  const ctx = useAnalysis();
  if (!id) return null;
  const c = ctx.chars.get(id);
  const name = c?.name ?? id;
  if (plain) return <span style={{ color: c?.color }}>{name}</span>;
  return (
    <a className="char" href={ctx.link("personajes", id)} style={{ color: c?.color }}>
      {name}
    </a>
  );
}

export function LabelLink({ name, line }: { name: string; line?: number }) {
  const ctx = useAnalysis();
  return (
    <a className="label-link" href={ctx.link("guion", line ? `${name}:${line}` : name)} title={name}>
      {labelTitle(ctx, name)}
    </a>
  );
}

/** Enlace a cualquier nodo del grafo: abre el guion de su label. */
export function NodeLink({ id }: { id: string }) {
  const ctx = useAnalysis();
  const n = ctx.nodes.get(id);
  const label = nodeLabel(ctx, id);
  const cls = `node-link kind-${n?.kind ?? "label"}`;
  if (!label || n?.kind === "missing" || n?.kind === "dynamic")
    return (
      <span className={cls} title={n?.title ?? undefined}>
        {nodeName(ctx, id)}
      </span>
    );
  const arg = n?.kind === "menu" && n.line ? `${label}:${n.line}` : label;
  return (
    <a className={cls} href={ctx.link("guion", arg)}>
      {nodeName(ctx, id)}
    </a>
  );
}

export function FlagPills({ flags }: { flags: Flags }) {
  return (
    <>
      {flags.start && <span className="pill start">{t("inicio")}</span>}
      {flags.ending && <span className="pill ending">{t("final")}</span>}
      {flags.subroutine && <span className="pill sub">{t("subrutina")}</span>}
      {flags.has_menu && <span className="pill menu">{t("decisión")}</span>}
      {flags.unreachable && <span className="pill dim">{t("inalcanzable")}</span>}
    </>
  );
}

export function Cond({ text, prefix }: { text: string; prefix?: string }) {
  return (
    <code className="cond" title={text}>
      {prefix ?? t("si")} {text}
    </code>
  );
}

function Row({ line, cls, children, hl }: { line: number; cls: string; children: ReactNode; hl?: number | null }) {
  return (
    <div className={`row ${cls} ${hl === line ? "hl" : ""}`} data-line={line}>
      <span className="ln">{line}</span>
      <div className="row-body">{children}</div>
    </div>
  );
}

export function ScriptBody({ nodes, highlight, showTech }: { nodes: BodyNode[]; highlight?: number | null; showTech: boolean }) {
  return (
    <div className="script">
      {nodes.map((n, i) => (
        <BodyItem key={i} node={n} highlight={highlight} showTech={showTech} />
      ))}
    </div>
  );
}

function BodyItem({ node: n, highlight, showTech }: { node: BodyNode; highlight?: number | null; showTech: boolean }) {
  const ctx = useAnalysis();
  const media = useContext(MediaCtx);
  switch (n.t) {
    case "say": {
      const c = ctx.chars.get(n.who);
      const narr = n.who === "narrator";
      return (
        <Row line={n.line} cls={narr ? "say narr" : "say"} hl={highlight}>
          {!narr && (
            <span className="who" style={{ color: c?.color }}>
              <CharName id={n.who} />
            </span>
          )}
          <span className="text">{stripTags(n.text)}</span>
        </Row>
      );
    }
    case "menu":
      return (
        <div className={`menu-block ${highlight === n.line ? "hl" : ""}`} data-line={n.line}>
          <div className="menu-head">
            <span className="ln">{n.line}</span>◆ {t("Decisión")}{n.name && <span className="muted"> ({n.name})</span>}
          </div>
          {n.captions.map((c, i) => (
            <BodyItem key={i} node={c} highlight={highlight} showTech={showTech} />
          ))}
          {n.choices.map((ch) => (
            <ChoiceBlock key={ch.id} choice={ch} highlight={highlight} showTech={showTech} />
          ))}
        </div>
      );
    case "if":
      return (
        <div className="if-block" data-line={n.line}>
          {n.branches.map((b, i) => (
            <div key={i} className="branch">
              <div className="branch-head" data-line={b.line}>
                <span className="ln">{b.line}</span>
                {b.cond === null ? <code className="cond">{t("si no")}</code> : <Cond text={b.cond} prefix={i === 0 ? t("si") : t("o si")} />}
              </div>
              <div className="indent">
                <ScriptBody nodes={b.body} highlight={highlight} showTech={showTech} />
              </div>
            </div>
          ))}
        </div>
      );
    case "while":
      return (
        <div className="if-block" data-line={n.line}>
          <div className="branch-head">
            <span className="ln">{n.line}</span>
            <Cond text={n.cond} prefix={t("mientras")} />
          </div>
          <div className="indent">
            <ScriptBody nodes={n.body} highlight={highlight} showTech={showTech} />
          </div>
        </div>
      );
    case "jump":
      return (
        <Row line={n.line} cls="flow" hl={highlight}>
          → {t("salta a")} <NodeLink id={n.target} />
        </Row>
      );
    case "call":
      return (
        <Row line={n.line} cls="flow" hl={highlight}>
          ↪ {t("llama a")} <NodeLink id={n.target} />
        </Row>
      );
    case "screen":
      return (
        <Row line={n.line} cls="flow" hl={highlight}>
          ▦ {n.show ? t("muestra la pantalla") : t("abre la pantalla")} <code>{n.screen}</code>
        </Row>
      );
    case "return":
      return (
        <Row line={n.line} cls="flow" hl={highlight}>
          ⏎ return{n.expr ? ` ${n.expr}` : ""}
        </Row>
      );
    case "label":
      return (
        <Row line={n.line} cls="flow" hl={highlight}>
          ⚑ {t("sigue en")} <LabelLink name={n.name} />
        </Row>
      );
    case "scene":
    case "show":
    case "hide":
    {
      if (!showTech && n.t === "hide") return null;
      const file = media && n.t !== "hide" ? ctx.imageFile(n.image) : null;
      const url = file ? ctx.assetUrl(file) : null;
      return (
        <Row line={n.line} cls="tech" hl={highlight}>
          {n.t === "scene" ? t("🎬 escena") : n.t === "show" ? t("🖼 muestra") : t("🖼 oculta")} <code>{n.image}</code>
          {showTech && n.at && <span className="muted"> at {n.at}</span>}
          {showTech && n.with && <span className="muted"> {t("con")} {n.with}</span>}
          {url && <img className={`thumb ${n.t}`} loading="lazy" src={url} alt={n.image} title={file!} />}
        </Row>
      );
    }
    case "audio": {
      const file = media && n.file ? ctx.audioFile(n.file) : null;
      const url = file ? ctx.assetUrl(file) : null;
      if (!showTech && !url) return null;
      return (
        <Row line={n.line} cls="tech" hl={highlight}>
          ♪ {n.action} {n.channel} {n.file && <code>{n.file}</code>}
          {url && <audio className="mini-audio" controls preload="none" src={url} />}
        </Row>
      );
    }
    case "python":
      if (!showTech) return null;
      return (
        <Row line={n.line} cls="tech" hl={highlight}>
          <pre className="code">{n.code}</pre>
        </Row>
      );
    case "with":
    case "other":
      if (!showTech) return null;
      return (
        <Row line={n.line} cls="tech" hl={highlight}>
          <code>{n.t === "with" ? `with ${n.expr}` : n.text}</code>
        </Row>
      );
  }
}

function ChoiceBlock({
  choice,
  highlight,
  showTech,
}: {
  choice: { id: string; text: string; cond: string | null; line: number; body: BodyNode[] };
  highlight?: number | null;
  showTech: boolean;
}) {
  const ctx = useAnalysis();
  const [open, setOpen] = useState(true);
  const [mid, idx] = choice.id.split("#");
  const info = ctx.menus.get(mid)?.choices[Number(idx)];
  return (
    <div className={`choice ${highlight === choice.line ? "hl" : ""}`} data-line={choice.line}>
      <button className="choice-head" onClick={() => setOpen(!open)}>
        <span className="ln">{choice.line}</span>
        <span className="caret">{open ? "▾" : "▸"}</span>
        <span className="choice-text">{stripTags(choice.text)}</span>
        {choice.cond && <Cond text={choice.cond} />}
        {info?.effects.map((e, i) => (
          <code key={i} className="effect">
            {e}
          </code>
        ))}
        {info?.offered === false && info.menu_reached && <span className="pill dim">{t("nunca aparece")}</span>}
        {info?.leads_to && info.leads_to.length > 0 && (
          <span className="leads" title={t("Finales posibles: {list}", { list: info.leads_to.join(", ") })}>
            🏁 {info.leads_to.length}
          </span>
        )}
      </button>
      {open && (
        <div className="indent">
          <ScriptBody nodes={choice.body} highlight={highlight} showTech={showTech} />
        </div>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
