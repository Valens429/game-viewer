import { t, useLang } from "../i18n";
import { useEffect, useMemo, useRef, useState } from "react";
import cytoscape, { type Core, type ElementDefinition } from "cytoscape";
import { CharName, Cond, FlagPills, LabelLink, NodeLink } from "../components";
import { useAnalysis } from "../store";
import type { GraphEdge, GraphNode } from "../types";
import { fmt, stripTags } from "../util";
import type { LayoutRequest, LayoutResponse } from "../layoutWorker";

const BIG = 2500; // con más nodos que esto se pregunta antes de dibujar
const OVERVIEW_FROM = 250; // desde acá el mapa completo arranca como vista por archivo
const FONT = "Inter, Segoe UI, system-ui, sans-serif";

function short(s: string, n: number) {
  s = stripTags(s).replace(/\s+/g, " ").trim();
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

function display(n: GraphNode, title?: string | null): string {
  switch (n.kind) {
    case "menu":
      return `◆ ${short(n.label, 28)}`;
    case "end":
      return `🏁 ${t("Fin")}`;
    case "return":
      return "⏎";
    case "dynamic":
      return `? ${short(n.label, 24)}`;
    case "missing":
      return `✕ ${n.label}`;
    default:
      return title ? short(title, 34) : n.label;
  }
}

// Ancho real del texto (para que las cajas no se pisen ni corten el nombre).
let measureCtx: CanvasRenderingContext2D | null = null;
function textWidth(text: string, px: number): number {
  measureCtx ??= document.createElement("canvas").getContext("2d");
  if (!measureCtx) return text.length * px * 0.6;
  measureCtx.font = `${px}px ${FONT}`;
  return measureCtx.measureText(text).width;
}

const LABEL_MAX = 168; // ancho máximo de los textos de opciones (después hace salto de línea)

const STYLE: cytoscape.StylesheetJson = [
  {
    selector: "node",
    style: {
      label: "data(label)",
      "font-size": 11,
      "font-family": FONT,
      color: "#dde3ee",
      "text-valign": "center",
      "text-halign": "center",
      "text-wrap": "ellipsis",
      "text-max-width": "data(tw)",
      "min-zoomed-font-size": 7,
      "background-color": "#262e3d",
      "border-width": 1.5,
      "border-color": "#3d4759",
      shape: "round-rectangle",
      width: "data(w)",
      height: "data(h)",
    },
  },
  { selector: "node.start", style: { "border-color": "#5ad18a", "border-width": 3, "background-color": "#1f3a2c" } },
  { selector: "node.ending", style: { "border-color": "#f0b43c", "border-width": 3, "background-color": "#3a311c" } },
  { selector: "node.sub", style: { "border-color": "#a68cf0", "border-style": "dashed" } },
  { selector: "node.unreach", style: { opacity: 0.5, "border-style": "dashed" } },
  {
    selector: "node.menu",
    style: { shape: "round-tag", "background-color": "#4a3218", "border-color": "#e0913c", color: "#f6d3a8", "font-size": 10 },
  },
  { selector: "node.end", style: { shape: "ellipse", "background-color": "#7a2626", "border-color": "#e35d5d" } },
  { selector: "node.return", style: { shape: "ellipse", "background-color": "#323a4a", color: "#9aa3b2" } },
  { selector: "node.dynamic", style: { shape: "hexagon", "background-color": "#4d4219", "border-color": "#c9a43a" } },
  { selector: "node.missing", style: { "background-color": "#4a2020", "border-color": "#e35d5d", "border-style": "dashed" } },
  {
    // Texto de una opción o condición: una "pastilla" en el medio de la flecha, con su propio lugar.
    selector: "node.elabel",
    style: {
      shape: "round-rectangle",
      "background-color": "#12161e",
      "border-width": 1,
      "border-color": "#3a4254",
      color: "#c9d1de",
      "font-size": 10,
      "text-wrap": "wrap",
      "text-max-width": LABEL_MAX + "px",
      "min-zoomed-font-size": 8,
    },
  },
  { selector: "node.elabel.choice", style: { "border-color": "#c98a45", color: "#f6d3a8" } },
  {
    selector: "node.filenode",
    style: {
      "text-wrap": "wrap",
      "font-size": 12,
      "min-zoomed-font-size": 0,
      "background-color": "#1e2533",
      "border-color": "#56627a",
      "line-height": 1.35,
    },
  },
  {
    selector: "edge.fileedge",
    style: {
      label: "data(lbl)",
      width: "mapData(n, 1, 40, 1.2, 6)",
      "font-size": 10,
      color: "#c9d1de",
      "text-background-color": "#12161e",
      "text-background-opacity": 1,
      "text-background-padding": "2px",
      "text-background-shape": "roundrectangle",
    },
  },
  { selector: "node.stub", style: { opacity: 0.45 } },
  { selector: "node.focus", style: { "border-color": "#ffffff", "border-width": 3 } },
  { selector: "node:selected", style: { "border-color": "#ffffff", "border-width": 3, "overlay-opacity": 0 } },
  {
    selector: "edge",
    style: {
      width: 1.5,
      "line-color": "#55617a",
      "target-arrow-color": "#55617a",
      "target-arrow-shape": "triangle",
      "arrow-scale": 0.8,
      "curve-style": "bezier",
    },
  },
  { selector: "edge.straight", style: { "curve-style": "straight" } },
  { selector: "edge.to-label", style: { "target-arrow-shape": "none" } },
  { selector: "edge.choice", style: { "line-color": "#c98a45", "target-arrow-color": "#c98a45" } },
  { selector: "edge.call", style: { "line-style": "dashed", "line-color": "#a68cf0", "target-arrow-color": "#a68cf0" } },
  { selector: "edge.fallthrough", style: { "line-style": "dotted" } },
  { selector: "edge.menu", style: { "line-color": "#e0913c", "target-arrow-color": "#e0913c" } },
  { selector: "edge.screen", style: { "line-style": "dashed", "line-color": "#4fc3c3", "target-arrow-color": "#4fc3c3" } },
  { selector: "edge.return, edge.end", style: { "line-color": "#3b4252", "target-arrow-color": "#3b4252" } },
  { selector: "edge.sel", style: { width: 3, "line-color": "#ffffff", "target-arrow-color": "#ffffff" } },
  { selector: ".faded", style: { opacity: 0.12 } },
];

/** Subrutinas auxiliares: se llaman, no tienen decisiones y solo vuelven (sprites, música, efectos). */
function helperLabels(nodes: GraphNode[], edges: GraphEdge[]): Set<string> {
  const out = new Map<string, GraphEdge[]>();
  for (const e of edges) {
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source)!.push(e);
  }
  const kind = new Map(nodes.map((n) => [n.id, n]));
  const cand = new Set(
    nodes.filter((n) => n.kind === "label" && n.flags?.subroutine && !n.flags.has_menu && !n.flags.ending).map((n) => n.id),
  );
  // Se descartan las que saltan a otro lado o llaman a algo que no es auxiliar (hasta estabilizar).
  let changed = true;
  while (changed) {
    changed = false;
    for (const id of [...cand]) {
      const ok = (out.get(id) ?? []).every((e) => {
        const t = kind.get(e.target);
        if (!t) return false;
        if (t.kind === "return" && t.parent === id) return true;
        if (e.type === "call") return cand.has(e.target);
        if (e.type === "fallthrough" || e.type === "jump") return cand.has(e.target);
        return false;
      });
      if (!ok) {
        cand.delete(id);
        changed = true;
      }
    }
  }
  return cand;
}

export default function MapView({ focus }: { focus: string | null }) {
  const ctx = useAnalysis();
  const { data, go } = ctx;
  const lang = useLang();
  const files = data.files.map((f) => f.path);
  const [file, setFile] = useState<string>("all");
  const [depth, setDepth] = useState(2);
  const [dir, setDir] = useState<"TB" | "LR">("TB");
  const [showText, setShowText] = useState(true);
  const [hideReturns, setHideReturns] = useState(false);
  const [hideHelpers, setHideHelpers] = useState(true);
  const [force, setForce] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [sel, setSel] = useState<{ kind: "node" | "edge"; id: string } | null>(null);
  const [search, setSearch] = useState(focus ?? "");
  const [layout, setLayout] = useState<{ key: string; positions: Record<string, { x: number; y: number }>; ms: number } | null>(
    null,
  );
  const [layoutError, setLayoutError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const workerRef = useRef<Worker | null>(null);
  const reqId = useRef(0);

  useEffect(() => setSearch(focus ?? ""), [focus]);

  const edgesById = useMemo(() => new Map(data.graph.edges.map((e) => [e.id, e])), [data]);
  const helpers = useMemo(() => helperLabels(data.graph.nodes, data.graph.edges), [data]);

  const visible = useMemo(() => {
    const nodes = data.graph.nodes;
    const edges = data.graph.edges;
    let ids: Set<string>;
    const stubs = new Set<string>();
    const hidden = new Set<string>();
    if (hideHelpers)
      for (const n of nodes)
        if (n.id !== focus && (helpers.has(n.id) || (n.kind === "return" && n.parent && helpers.has(n.parent)))) hidden.add(n.id);
    if (focus && ctx.nodes.has(focus)) {
      const adj = new Map<string, string[]>();
      for (const e of edges) {
        if (hidden.has(e.source) || hidden.has(e.target)) continue;
        if (!adj.has(e.source)) adj.set(e.source, []);
        if (!adj.has(e.target)) adj.set(e.target, []);
        adj.get(e.source)!.push(e.target);
        adj.get(e.target)!.push(e.source);
      }
      ids = new Set([focus]);
      let frontier = [focus];
      for (let d = 0; d < depth; d++) {
        const next: string[] = [];
        for (const n of frontier)
          for (const m of adj.get(n) ?? [])
            if (!ids.has(m)) {
              ids.add(m);
              next.push(m);
            }
        frontier = next;
      }
    } else if (file !== "all") {
      ids = new Set(nodes.filter((n) => n.file === file && !hidden.has(n.id)).map((n) => n.id));
      for (const e of edges) {
        if (hidden.has(e.source) || hidden.has(e.target)) continue;
        if (ids.has(e.source) && !ids.has(e.target)) stubs.add(e.target);
        if (ids.has(e.target) && !ids.has(e.source)) stubs.add(e.source);
      }
      stubs.forEach((s) => ids.add(s));
    } else {
      ids = new Set(nodes.filter((n) => !hidden.has(n.id)).map((n) => n.id));
    }
    if (hideReturns) for (const n of nodes) if (n.kind === "return" && n.id !== focus) ids.delete(n.id);
    return { ids, stubs, hiddenHelpers: hideHelpers ? [...helpers].filter((h) => h !== focus).length : 0 };
  }, [data, ctx.nodes, focus, depth, file, hideReturns, hideHelpers, helpers]);

  // Juegos grandes: el mapa completo no se puede leer. Se arranca con una vista por archivo
  // (capítulo) y al hacer clic en uno se abre su mapa.
  const overview = !focus && file === "all" && visible.ids.size > OVERVIEW_FROM && !showAll;
  const tooBig = !overview && visible.ids.size > BIG && !force;

  const overviewElements = useMemo<ElementDefinition[]>(() => {
    if (!overview) return [];
    const fileOf = (id: string): string | null => {
      const n = ctx.nodes.get(id);
      if (!n) return null;
      return n.file ?? (n.parent ? ctx.nodes.get(n.parent)?.file ?? null : null);
    };
    const stats = new Map(data.files.map((f) => [f.path, f]));
    const out: ElementDefinition[] = [];
    const used = new Set<string>();
    const links = new Map<string, number>();
    for (const e of data.graph.edges) {
      if (!visible.ids.has(e.source) || !visible.ids.has(e.target)) continue;
      const a = fileOf(e.source);
      const b = fileOf(e.target);
      if (!a || !b) continue;
      used.add(a).add(b);
      if (a !== b) links.set(`${a}\u0000${b}`, (links.get(`${a}\u0000${b}`) ?? 0) + 1);
    }
    const withNodes = new Set<string>();
    for (const id of visible.ids) {
      const f = fileOf(id);
      if (f) withNodes.add(f);
    }
    for (const f of data.files) {
      if (!withNodes.has(f.path)) continue; // solo subrutinas auxiliares (ocultas) o nada
      if (!used.has(f.path) && !f.labels) continue;
      const st = stats.get(f.path)!;
      const line2 = `${t("{n} labels", { n: st.labels })} · ${t("{n} palabras", { n: fmt(st.words) })}`;
      const label = `${f.path}\n${line2}`;
      const w = Math.min(280, Math.max(textWidth(f.path, 12), textWidth(line2, 10)) + 30);
      const hasStart = data.labels.some((l) => l.file === f.path && l.flags.start);
      const hasEnd = data.labels.some((l) => l.file === f.path && l.flags.ending);
      out.push({
        data: { id: `F:${f.path}`, label, w, h: 46, tw: w - 16, file: f.path },
        classes: `filenode ${hasStart ? "start" : ""} ${hasEnd ? "ending" : ""}`,
      });
    }
    const ids = new Set(out.map((o) => o.data.id));
    let i = 0;
    for (const [k, n] of links) {
      const [a, b] = k.split("\u0000");
      if (!ids.has(`F:${a}`) || !ids.has(`F:${b}`)) continue;
      out.push({ data: { id: `FE${i++}`, source: `F:${a}`, target: `F:${b}`, lbl: String(n), n }, classes: "fileedge" });
    }
    return out;
  }, [overview, data, visible, ctx.nodes, lang]);

  // Elementos del mapa. Los textos de opciones son nodos propios ("pastillas") para que
  // el layout les reserve lugar y no se encimen con nada.
  const detailElements = useMemo<ElementDefinition[]>(() => {
    if (tooBig || overview) return [];
    const out: ElementDefinition[] = [];
    const big = visible.ids.size > 400;
    for (const n of data.graph.nodes) {
      if (!visible.ids.has(n.id)) continue;
      const label = display(n, ctx.labels.get(n.id)?.title);
      const cls: string[] = [n.kind];
      if (n.flags?.start) cls.push("start");
      if (n.flags?.ending) cls.push("ending");
      if (n.flags?.subroutine) cls.push("sub");
      if (n.flags?.unreachable) cls.push("unreach");
      if (visible.stubs.has(n.id)) cls.push("stub");
      if (n.id === focus) cls.push("focus");
      const px = n.kind === "menu" ? 10 : 11;
      let w = Math.min(260, Math.max(40, textWidth(label, px) + 26));
      let h = 30;
      if (n.kind === "return") (w = 30), (h = 22);
      if (n.kind === "end") (w = 64), (h = 28);
      out.push({ data: { id: n.id, label, w, h, tw: w - 14 }, classes: cls.join(" ") });
    }
    for (const e of data.graph.edges) {
      if (!visible.ids.has(e.source) || !visible.ids.has(e.target)) continue;
      const cls: string[] = [e.type];
      if (e.choice) cls.push("choice");
      if (big) cls.push("straight");
      const lbl = showText ? (e.choice ? short(e.choice, 70) : e.conds.length ? short(e.conds.join(" y "), 70) : "") : "";
      if (!lbl) {
        out.push({ data: { id: e.id, source: e.source, target: e.target, orig: e.id }, classes: cls.join(" ") });
        continue;
      }
      const tw = textWidth(lbl, 10);
      const lines = Math.min(3, Math.ceil(tw / LABEL_MAX));
      const lid = `L:${e.id}`;
      out.push({
        data: { id: lid, label: lbl, w: Math.min(LABEL_MAX, tw) + 14, h: 8 + lines * 13, tw: LABEL_MAX, orig: e.id },
        classes: `elabel ${e.choice ? "choice" : ""}`,
      });
      out.push({ data: { id: `${e.id}:a`, source: e.source, target: lid, orig: e.id }, classes: `${cls.join(" ")} to-label` });
      out.push({ data: { id: `${e.id}:b`, source: lid, target: e.target, orig: e.id }, classes: cls.join(" ") });
    }
    return out;
  }, [data, visible, tooBig, overview, showText, focus, lang]);

  const elements = overview ? overviewElements : detailElements;

  const layoutKey = useMemo(() => `${dir}|${elements.length}|${elements.map((e) => e.data.id).join(",").length}`, [elements, dir]);

  // Pedir el layout al worker cada vez que cambian los elementos.
  useEffect(() => {
    if (tooBig || elements.length === 0) return;
    workerRef.current ??= new Worker(new URL("../layoutWorker.ts", import.meta.url), { type: "module" });
    const worker = workerRef.current;
    const id = ++reqId.current;
    setLayoutError(null);
    const req: LayoutRequest = {
      id,
      dir,
      nodes: elements.filter((e) => e.data.source === undefined).map((e) => ({ id: e.data.id!, w: e.data.w, h: e.data.h })),
      edges: elements
        .filter((e) => e.data.source !== undefined)
        .map((e) => ({ id: e.data.id!, source: e.data.source, target: e.data.target })),
    };
    worker.onmessage = (ev: MessageEvent<LayoutResponse>) => {
      if (ev.data.id !== reqId.current) return; // llegó tarde: ya se pidió otro
      if (ev.data.error) setLayoutError(ev.data.error);
      else {
        setLayout({ key: layoutKey, positions: ev.data.positions, ms: ev.data.ms });
      }
    };
    worker.postMessage(req);
  }, [elements, dir, tooBig, layoutKey]);

  useEffect(() => () => workerRef.current?.terminate(), []);

  const ready = layout !== null && layout.key === layoutKey;

  useEffect(() => {
    if (!box.current || tooBig || !ready) return;
    const big = elements.length > 1500;
    const cy = cytoscape({
      container: box.current,
      elements: elements.map((e) => (e.data.source === undefined ? { ...e, position: layout!.positions[e.data.id!] } : e)),
      style: STYLE,
      layout: { name: "preset" },
      wheelSensitivity: 0.25,
      minZoom: 0.03,
      maxZoom: 3,
      pixelRatio: "auto",
      textureOnViewport: big,
      hideEdgesOnViewport: big,
      motionBlur: false,
    });
    cyRef.current = cy;
    const origOf = (el: cytoscape.SingularElementArgument) => (el.data("orig") as string | undefined) ?? el.id();
    cy.on("tap", "node", (ev) => {
      const t = ev.target;
      if (t.hasClass("filenode")) setFile(t.data("file"));
      else if (t.hasClass("elabel")) setSel({ kind: "edge", id: origOf(t) });
      else setSel({ kind: "node", id: t.id() });
    });
    cy.on("tap", "edge", (ev) => {
      if (!ev.target.hasClass("fileedge")) setSel({ kind: "edge", id: origOf(ev.target) });
    });
    cy.on("tap", (ev) => {
      if (ev.target === cy) setSel(null);
    });
    cy.on("dbltap", "node", (ev) => {
      if (!ev.target.hasClass("elabel")) go("mapa", ev.target.id());
    });
    if (focus && cy.$id(focus).nonempty()) {
      cy.fit(undefined, 40);
      if (cy.zoom() < 0.6) cy.zoom({ level: 0.6, renderedPosition: cy.$id(focus).renderedPosition() });
      cy.center(cy.$id(focus));
    } else {
      cy.fit(undefined, 30);
      // mapa enorme: encajarlo todo deja los textos ilegibles; se arranca con zoom legible desde el inicio
      if (cy.zoom() < 0.5 && cy.nodes().length > 12) {
        const start = cy.nodes(".start, .filenode.start").first();
        const root = start.nonempty() ? start : cy.nodes().roots().first();
        cy.zoom({ level: 0.6, renderedPosition: { x: cy.width() / 2, y: 110 } });
        if (root.nonempty()) cy.pan({ x: cy.width() / 2 - root.position().x * cy.zoom(), y: 110 - root.position().y * cy.zoom() });
      }
    }
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [ready, layout, elements, tooBig, focus, go]);

  // Resaltar vecinos del elemento seleccionado.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass("faded sel");
    if (!sel) return;
    let keep;
    if (sel.kind === "node") {
      const el = cy.getElementById(sel.id);
      if (el.empty()) return;
      // incluir las pastillas de texto y lo que está del otro lado
      const near = el.closedNeighborhood();
      keep = near.union(near.nodes(".elabel").closedNeighborhood());
    } else {
      const parts = cy.elements().filter((x) => x.data("orig") === sel.id);
      if (parts.empty()) return;
      parts.edges().addClass("sel");
      keep = parts.union(parts.connectedNodes());
    }
    cy.elements().not(keep).addClass("faded");
  }, [sel, ready, elements]);

  const labelNames = useMemo(() => data.labels.map((l) => l.name), [data]);

  return (
    <div className="map-page">
      <div className="toolbar">
        <label>
          {t("Archivo")}
          <select value={file} onChange={(e) => setFile(e.target.value)} disabled={!!focus}>
            <option value="all">{t("Todos")}</option>
            {files.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </label>
        {file !== "all" && !focus && visible.ids.size > 0 && (
          <button className="ghost" onClick={() => setFile("all")}>
            ← {t("Todos los archivos")}
          </button>
        )}
        {overview && (
          <button className="ghost" onClick={() => setShowAll(true)} title={t("Puede quedar muy ancho y difícil de leer")}>
            {t("Ver todos los nodos igual")}
          </button>
        )}
        {showAll && file === "all" && !focus && (
          <button className="ghost" onClick={() => setShowAll(false)}>
            {t("Vista por archivo")}
          </button>
        )}
        <form
          className="inline"
          onSubmit={(e) => {
            e.preventDefault();
            if (ctx.nodes.has(search)) go("mapa", search);
          }}
        >
          <label>
            {t("Enfocar")}
            <input list="labels-dl" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("nombre de label")} />
          </label>
          <datalist id="labels-dl">
            {labelNames.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
          <button type="submit" disabled={!ctx.nodes.has(search)}>
            {t("Ir")}
          </button>
        </form>
        {focus && (
          <>
            <label>
              {t("Profundidad")}
              <select value={depth} onChange={(e) => setDepth(Number(e.target.value))}>
                {[1, 2, 3, 4, 5, 6, 8].map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </label>
            <button className="ghost" onClick={() => go("mapa")}>
              {t("Ver todo")}
            </button>
          </>
        )}
        <label>
          {t("Dirección")}
          <select value={dir} onChange={(e) => setDir(e.target.value as "TB" | "LR")}>
            <option value="TB">↓ {t("Vertical")}</option>
            <option value="LR">→ {t("Horizontal")}</option>
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={showText} onChange={(e) => setShowText(e.target.checked)} /> {t("Textos de opciones")}
        </label>
        <label className="check" title={t("Labels que solo muestran sprites, música o efectos y vuelven")}>
          <input type="checkbox" checked={hideHelpers} onChange={(e) => setHideHelpers(e.target.checked)} /> {t("Ocultar subrutinas auxiliares")}{helpers.size > 0 && ` (${fmt(helpers.size)})`}
        </label>
        <label className="check">
          <input type="checkbox" checked={hideReturns} onChange={(e) => setHideReturns(e.target.checked)} /> {t("Ocultar returns")}
        </label>
        <button className="ghost" onClick={() => cyRef.current?.fit(undefined, 30)}>
          {t("Ajustar")}
        </button>
        <span className="muted small">
          {overview
            ? t("Vista por archivo: {n} nodos en {f} archivos · clic en un archivo para abrir su mapa", { n: fmt(visible.ids.size), f: overviewElements.filter((e) => e.data.source === undefined).length })
            : `${t("{n} nodos", { n: fmt(visible.ids.size) })}${ready && layout ? ` · ${t("acomodado en {s} s", { s: (layout.ms / 1000).toFixed(1) })}` : ""} · ${t("doble clic para enfocar")}`}
        </span>
      </div>

      <div className="map-wrap">
        {tooBig ? (
          <div className="center-msg">
            <p>
              {t("El mapa completo tiene {n} nodos y puede tardar en dibujarse.", { n: fmt(visible.ids.size) })}
              <br />
              {t("Elegí un archivo o enfocá una label para verlo por partes.")}
            </p>
            <button onClick={() => setForce(true)}>{t("Dibujarlo igual")}</button>
          </div>
        ) : (
          <>
            <div ref={box} className="cy" />
            {!ready && !layoutError && (
              <div className="map-loading">
                <div className="spinner" />
                <p>{t("Acomodando {n} nodos…", { n: fmt(visible.ids.size) })}</p>
              </div>
            )}
            {layoutError && <div className="map-loading err">{t("No se pudo acomodar el mapa:")} {layoutError}</div>}
          </>
        )}
        <Legend />
        {sel && (
          <aside className="map-panel">
            <button className="icon-btn close" onClick={() => setSel(null)}>
              ✕
            </button>
            {sel.kind === "node" ? <NodePanel id={sel.id} /> : <EdgePanel edge={edgesById.get(sel.id)} />}
          </aside>
        )}
      </div>
    </div>
  );
}

function Legend() {
  return (
    <div className="legend">
      <span>
        <i className="lg start" /> {t("inicio")}
      </span>
      <span>
        <i className="lg ending" /> {t("final")}
      </span>
      <span>
        <i className="lg sub" /> {t("subrutina")}
      </span>
      <span>
        <i className="lg menu" /> {t("decisión")}
      </span>
      <span>
        <i className="ln-call" /> call
      </span>
      <span>
        <i className="ln-fall" /> {t("sigue de largo")}
      </span>
      <span>
        <i className="ln-screen" /> {t("pantalla")}
      </span>
    </div>
  );
}

function EdgeLine({ e, dirOut }: { e: GraphEdge; dirOut: boolean }) {
  const TYPE: Record<string, string> = {
    jump: t("salta"),
    call: t("llama"),
    fallthrough: t("sigue"),
    menu: t("decisión"),
    screen: t("pantalla"),
    return: "return",
    end: t("fin"),
  };
  return (
    <li>
      <span className="pill">{TYPE[e.type] ?? e.type}</span> {dirOut ? "→" : "←"} <NodeLink id={dirOut ? e.target : e.source} />
      {e.choice && <div className="small choice-text">“{stripTags(e.choice)}”</div>}
      {e.conds.map((c, i) => (
        <Cond key={i} text={c} />
      ))}
    </li>
  );
}

function NodePanel({ id }: { id: string }) {
  const ctx = useAnalysis();
  const n = ctx.nodes.get(id);
  if (!n) return null;
  const out = ctx.data.graph.edges.filter((e) => e.source === id);
  const inc = ctx.data.graph.edges.filter((e) => e.target === id);
  const label = n.kind === "label" ? ctx.labels.get(id) : undefined;
  const menu = n.kind === "menu" ? ctx.menus.get(id) : undefined;
  return (
    <div>
      <h3>{display(n)}</h3>
      {n.file && (
        <p className="muted small">
          {n.file}
          {n.line ? `:${n.line}` : ""}
        </p>
      )}
      {label && (
        <>
          <p>
            <FlagPills flags={label.flags} />
          </p>
          <p className="small">
            {t("{n} líneas", { n: fmt(label.lines) })} · {t("{n} palabras", { n: fmt(label.words) })}
          </p>
          {label.speakers.length > 0 && (
            <p className="small">
              {t("Hablan:")}{" "}
              {label.speakers.slice(0, 6).map((s, i) => (
                <span key={s}>
                  {i > 0 && ", "}
                  <CharName id={s} />
                </span>
              ))}
            </p>
          )}
          <p>
            <a className="btn" href={ctx.link("guion", id)}>
              {t("Abrir guion")}
            </a>{" "}
            <a className="btn ghost" href={ctx.link("mapa", id)}>
              {t("Enfocar")}
            </a>{" "}
            {ctx.data.game.engine !== "clickteam" && (
              <a className="btn primary" href={ctx.link("jugar", id)}>
                ▶ {t("Jugar desde acá")}
              </a>
            )}
          </p>
        </>
      )}
      {menu && (
        <>
          {menu.caption && (
            <p>
              <CharName id={menu.caption.who} plain />: “{stripTags(menu.caption.text)}”
            </p>
          )}
          <p className="small">
            {t("En")} <LabelLink name={menu.label} line={menu.line} />
          </p>
          <ol className="choices-list">
            {menu.choices.map((c) => (
              <li key={c.id}>
                <strong>{stripTags(c.text)}</strong>
                {c.condition && <Cond text={c.condition} />}
                {c.effects.map((e, i) => (
                  <code key={i} className="effect">
                    {e}
                  </code>
                ))}
              </li>
            ))}
          </ol>
        </>
      )}
      {n.kind === "end" && <p>{t("El juego termina acá (vuelve al menú principal).")}</p>}
      {n.kind === "return" && <p>{t("Vuelve a quien llamó a esta label.")}</p>}
      {n.kind === "dynamic" && (
        <p>
          {t("Salto dinámico: el destino se calcula al jugar con")} <code>{n.title ?? n.label}</code>.
        </p>
      )}
      {n.kind === "missing" && <p>{t("Se salta a esta label pero no está definida en los scripts.")}</p>}
      {out.length > 0 && (
        <>
          <h4>{t("Sale hacia")}</h4>
          <ul className="edge-list">
            {out.map((e) => (
              <EdgeLine key={e.id} e={e} dirOut />
            ))}
          </ul>
        </>
      )}
      {inc.length > 0 && (
        <>
          <h4>{t("Llega desde")}</h4>
          <ul className="edge-list">
            {inc.map((e) => (
              <EdgeLine key={e.id} e={e} dirOut={false} />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function EdgePanel({ edge }: { edge: GraphEdge | undefined }) {
  if (!edge) return null;
  return (
    <div>
      <h3>{t("Conexión")}</h3>
      <p>
        <NodeLink id={edge.source} /> → <NodeLink id={edge.target} />
      </p>
      <p className="small">{t("Tipo")}: {edge.type}</p>
      {edge.choice && <p>{t("Opción elegida:")} “{stripTags(edge.choice)}”</p>}
      {edge.conds.length > 0 && (
        <div>
          {t("Condiciones:")}{" "}
          {edge.conds.map((c, i) => (
            <Cond key={i} text={c} />
          ))}
        </div>
      )}
    </div>
  );
}
