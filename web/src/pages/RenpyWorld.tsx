import { t } from "../i18n";
import { useEffect, useMemo, useRef, useState } from "react";
import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";
import { Lightbox } from "../lightbox";
import { useAnalysis } from "../store";
import type { BodyNode } from "../types";

cytoscape.use(dagre);

/**
 * Mundo (Ren'Py): los lugares de la historia. Cada fondo (`scene bg …`) es un lugar, dibujado en miniatura,
 * y las flechas van de un fondo al siguiente según el orden en que el guion los muestra (dentro de una label
 * y entre labels que se saltan una a otra). Click en un lugar: se ve grande, con las labels donde sale.
 */

type Place = { key: string; name: string; labels: Map<string, number>; reachable: boolean };
type Link = { from: string; to: string; count: number };

const norm = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();

/** Fondos (`scene`) de una label en el orden en que aparecen, entrando en menús, ifs y bucles. */
function scenesOf(body: BodyNode[], out: string[] = []): string[] {
  for (const n of body) {
    if (n.t === "scene") {
      if ((n.layer ?? "master") === "master" && n.image && norm(n.image) !== "black") out.push(n.image.trim());
    } else if (n.t === "menu") n.choices.forEach((c) => scenesOf(c.body, out));
    else if (n.t === "if") n.branches.forEach((b) => scenesOf(b.body, out));
    else if (n.t === "while") scenesOf(n.body, out);
  }
  return out;
}

export default function RenpyWorld() {
  const ctx = useAnalysis();
  const { data, imageFile, assetUrl, link } = ctx;
  const box = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const [filter, setFilter] = useState<"reach" | "all">("reach");
  const [sel, setSel] = useState<string | null>(null);
  const [big, setBig] = useState(false);

  const { places, links } = useMemo(() => {
    const places = new Map<string, Place>();
    const seqs = new Map<string, string[]>(); // label → claves de lugar, en orden
    for (const l of data.labels) {
      const names = scenesOf(l.body);
      const keys = names.map((nm) => {
        const key = norm(nm);
        let p = places.get(key);
        if (!p) places.set(key, (p = { key, name: nm, labels: new Map(), reachable: false }));
        p.labels.set(l.name, (p.labels.get(l.name) ?? 0) + 1);
        if (!l.flags.unreachable) p.reachable = true;
        return key;
      });
      seqs.set(l.name, keys);
    }
    const pairs = new Map<string, Link>();
    const add = (from: string, to: string) => {
      if (from === to) return;
      const k = `${from}>${to}`;
      const cur = pairs.get(k);
      if (cur) cur.count++;
      else pairs.set(k, { from, to, count: 1 });
    };
    for (const keys of seqs.values()) for (let i = 1; i < keys.length; i++) add(keys[i - 1], keys[i]);
    const owner = new Map(data.graph.nodes.map((n) => [n.id, n.label]));
    for (const e of data.graph.edges) {
      if (!["jump", "call", "fallthrough", "menu", "screen"].includes(e.type)) continue;
      const from = owner.get(e.source);
      const to = owner.get(e.target) ?? e.target;
      if (!from || from === to) continue;
      const a = seqs.get(from);
      const b = seqs.get(to);
      if (a?.length && b?.length) add(a[a.length - 1], b[0]);
    }
    return { places, links: [...pairs.values()] };
  }, [data]);

  const shown = useMemo(() => [...places.values()].filter((p) => filter === "all" || p.reachable), [places, filter]);

  useEffect(() => {
    if (!box.current) return;
    const ids = new Set(shown.map((p) => p.key));
    const cy = cytoscape({
      container: box.current,
      elements: [
        ...shown.map((p) => ({ data: { id: p.key, label: p.name }, classes: p.reachable ? "" : "unreach" })),
        ...links.filter((l) => ids.has(l.from) && ids.has(l.to)).map((l) => ({ data: { id: `${l.from}>${l.to}`, source: l.from, target: l.to } })),
      ],
      style: [
        {
          selector: "node",
          style: {
            shape: "round-rectangle", width: 160, height: 90, "background-color": "#1b1f2a", "background-fit": "contain", "background-clip": "node",
            "border-width": 2, "border-color": "#3a4152", label: "data(label)", color: "#d8dbe3", "font-size": 13, "text-valign": "bottom",
            "text-margin-y": 6, "text-background-color": "#11141b", "text-background-opacity": 0.85, "text-background-padding": "2px",
            "text-wrap": "ellipsis", "text-max-width": "200px",
          },
        },
        { selector: "node.unreach", style: { opacity: 0.45 } },
        { selector: "node:selected", style: { "border-color": "#ef7fa2", "border-width": 4 } },
        {
          selector: "edge",
          style: { width: 2, "line-color": "#5b6478", "target-arrow-color": "#5b6478", "target-arrow-shape": "triangle", "curve-style": "bezier", opacity: 0.8 },
        },
        { selector: "edge.hl", style: { "line-color": "#ef7fa2", "target-arrow-color": "#ef7fa2", width: 3, opacity: 1, "z-index": 9 } },
      ],
      layout: { name: "dagre", rankDir: "LR", nodeSep: 40, rankSep: 90, padding: 30 } as cytoscape.LayoutOptions,
      wheelSensitivity: 0.8,
      minZoom: 0.05,
      maxZoom: 4,
    });
    cyRef.current = cy;
    for (const p of shown) {
      const f = imageFile(p.name);
      const url = f ? assetUrl(f) : null;
      if (url) cy.$id(p.key).style({ "background-image": url });
    }
    cy.on("tap", "node", (ev) => setSel(ev.target.id()));
    cy.on("tap", (ev) => ev.target === cy && setSel(null));
    cy.on("mouseover", "node", (ev) => ev.target.connectedEdges().addClass("hl"));
    cy.on("mouseout", "node", (ev) => ev.target.connectedEdges().removeClass("hl"));
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [shown, links, imageFile, assetUrl]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || sel === null) return;
    const n = cy.$id(sel);
    if (n.nonempty() && !n.selected()) {
      cy.nodes().unselect();
      n.select();
      cy.animate({ center: { eles: n } }, { duration: 300 });
    }
  }, [sel]);

  function zoomBy(f: number) {
    const cy = cyRef.current;
    if (cy) cy.zoom({ level: cy.zoom() * f, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  const cur = sel ? places.get(sel) : null;
  const file = cur ? imageFile(cur.name) : null;
  const src = file ? assetUrl(file) : null;
  const out = sel ? links.filter((l) => l.from === sel) : [];
  const inc = sel ? links.filter((l) => l.to === sel) : [];

  return (
    <div className="world">
      <div className="world-bar">
        <h2>{t("Mundo")}</h2>
        <span className="muted small">{t("{n} lugares", { n: shown.length })}</span>
        <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
          <option value="reach">{t("Lugares a los que se llega desde el inicio")}</option>
          <option value="all">{t("Todos los lugares")}</option>
        </select>
        <button className="btn ghost small" onClick={() => cyRef.current?.fit(undefined, 30)}>{t("Ajustar")}</button>
        <button className="btn ghost small" title={t("Acercar")} onClick={() => zoomBy(1.5)}>+</button>
        <button className="btn ghost small" title={t("Alejar")} onClick={() => zoomBy(1 / 1.5)}>−</button>
      </div>
      <div className="world-main">
        <div ref={box} className="world-graph" />
        {cur && (
          <aside className="world-side">
            <h3>{cur.name}</h3>
            <p className="muted small">{cur.reachable ? t("{n} label(s)", { n: cur.labels.size }) : t("no se llega desde el inicio")}</p>
            {src && (
              <div className="world-preview clickable" onClick={() => setBig(true)}>
                <img src={src} alt={cur.name} style={{ width: "100%", display: "block" }} />
              </div>
            )}
            {big && src && <Lightbox src={src} title={cur.name} filename={(file ?? cur.name).split("/").pop()!} onClose={() => setBig(false)} />}
            <h4>{t("Sale en")}</h4>
            {[...cur.labels].slice(0, 40).map(([lb, n]) => (
              <div key={lb} className="p-row">
                <a className="link" href={link("guion", lb)}>{lb}</a>
                {n > 1 && <span className="muted small">×{n}</span>}
                <a className="btn primary small" href={link("jugar", lb)}>▶</a>
              </div>
            ))}
            {out.length > 0 && <h4>{t("Lleva a")}</h4>}
            {out.map((l) => (
              <button key={l.to} className="link block" onClick={() => setSel(l.to)}>
                → {places.get(l.to)?.name} <span className="muted small">×{l.count}</span>
              </button>
            ))}
            {inc.length > 0 && <h4>{t("Se llega desde")}</h4>}
            {inc.map((l) => (
              <button key={l.from} className="link block" onClick={() => setSel(l.from)}>
                ← {places.get(l.from)?.name} <span className="muted small">×{l.count}</span>
              </button>
            ))}
          </aside>
        )}
      </div>
    </div>
  );
}
