import { t } from "../i18n";
import { useEffect, useMemo, useRef, useState } from "react";
import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";
import { parseDefault, type Env } from "../pyeval";
import { mapThumbnail, RMMapView } from "../rmmap";
import { useAnalysis } from "../store";

cytoscape.use(dagre);

/**
 * Mundo (RPG Maker): todos los mapas dibujados en miniatura y unidos con flechas según a qué mapa
 * lleva cada uno (transferencias de los eventos). Click en un mapa: se ve grande, con sus eventos.
 */

type Link = { from: number; to: number; count: number };

function mapOf(id: string): number | null {
  const m = /^map(\d+)/.exec(id) ?? /^menu:.*Map(\d+)\./i.exec(id);
  return m ? Number(m[1]) : null;
}

export default function World() {
  const ctx = useAnalysis();
  const { data, aid } = ctx;
  const box = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const [filter, setFilter] = useState<"reach" | "linked" | "all">("reach");
  const [sel, setSel] = useState<number | null>(null);
  const [done, setDone] = useState(0);

  const env = useMemo(() => {
    const e: Env = {};
    for (const v of data.variables) {
      const d = parseDefault(v.default);
      if (d !== undefined) e[v.name] = d;
    }
    return e;
  }, [data]);

  const { maps, links } = useMemo(() => {
    const maps = new Map<number, { id: number; title: string; reachable: boolean }>();
    for (const l of data.labels) {
      if (l.kind !== "map") continue;
      const id = mapOf(l.name);
      if (id !== null) maps.set(id, { id, title: l.title ?? l.name, reachable: !l.flags.unreachable });
    }
    const pairs = new Map<string, Link>();
    for (const e of data.graph.edges) {
      if (e.type !== "jump" || !/^map\d+$/.test(e.target)) continue;
      const from = mapOf(e.source);
      const to = mapOf(e.target);
      if (from === null || to === null || from === to || !maps.has(from) || !maps.has(to)) continue;
      const key = `${from}>${to}`;
      const cur = pairs.get(key);
      if (cur) cur.count++;
      else pairs.set(key, { from, to, count: 1 });
    }
    return { maps, links: [...pairs.values()] };
  }, [data]);

  const shown = useMemo(() => {
    const linked = new Set<number>();
    links.forEach((l) => (linked.add(l.from), linked.add(l.to)));
    return [...maps.values()].filter((m) => filter === "all" || (filter === "reach" ? m.reachable : linked.has(m.id)));
  }, [maps, links, filter]);

  useEffect(() => {
    if (!box.current) return;
    const ids = new Set(shown.map((m) => m.id));
    const cy = cytoscape({
      container: box.current,
      elements: [
        ...shown.map((m) => ({
          data: { id: `m${m.id}`, label: m.title, map: m.id },
          classes: m.reachable ? "" : "unreach",
        })),
        ...links
          .filter((l) => ids.has(l.from) && ids.has(l.to))
          .map((l) => ({ data: { id: `l${l.from}_${l.to}`, source: `m${l.from}`, target: `m${l.to}`, count: l.count } })),
      ],
      style: [
        {
          selector: "node",
          style: {
            shape: "round-rectangle",
            width: 120,
            height: 90,
            "background-color": "#1b1f2a",
            "background-fit": "contain",
            "background-clip": "node",
            "border-width": 2,
            "border-color": "#3a4152",
            label: "data(label)",
            color: "#d8dbe3",
            "font-size": 13,
            "text-valign": "bottom",
            "text-margin-y": 6,
            "text-background-color": "#11141b",
            "text-background-opacity": 0.85,
            "text-background-padding": "2px",
            "text-wrap": "ellipsis",
            "text-max-width": "200px",
          },
        },
        { selector: "node.unreach", style: { opacity: 0.45 } },
        { selector: "node:selected", style: { "border-color": "#ef7fa2", "border-width": 4 } },
        {
          selector: "edge",
          style: {
            width: 2,
            "line-color": "#5b6478",
            "target-arrow-color": "#5b6478",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            "arrow-scale": 1.1,
            opacity: 0.8,
          },
        },
        { selector: "edge.hl", style: { "line-color": "#ef7fa2", "target-arrow-color": "#ef7fa2", width: 3, opacity: 1, "z-index": 9 } },
      ],
      layout: { name: "dagre", rankDir: "LR", nodeSep: 40, rankSep: 90, padding: 30 } as cytoscape.LayoutOptions,
      wheelSensitivity: 0.8,
      minZoom: 0.05,
      maxZoom: 4,
    });
    cyRef.current = cy;
    cy.on("tap", "node", (ev) => setSel(ev.target.data("map")));
    cy.on("tap", (ev) => ev.target === cy && setSel(null));
    cy.on("mouseover", "node", (ev) => ev.target.connectedEdges().addClass("hl"));
    cy.on("mouseout", "node", (ev) => ev.target.connectedEdges().removeClass("hl"));

    // miniaturas: de a 4 a la vez; cada nodo toma el tamaño proporcional al mapa
    let alive = true;
    let n = 0;
    setDone(0);
    const queue = shown.map((m) => m.id);
    const worker = async () => {
      while (alive && queue.length) {
        const id = queue.shift()!;
        try {
          const th = await mapThumbnail(aid, id, ctx.assetUrl, env, 400);
          if (!alive) return;
          if (th) {
            const k = Math.min(1, 200 / Math.max(th.w, th.h));
            cy.$id(`m${id}`).style({ "background-image": th.url, width: Math.max(40, th.w * k), height: Math.max(30, th.h * k) });
          }
        } catch {
          /* mapa que no se pudo dibujar: queda el cuadro vacío */
        }
        setDone(++n);
      }
    };
    void Promise.all([worker(), worker(), worker(), worker()]).then(() => {
      if (!alive) return;
      // ya con el tamaño real de cada mapa: se vuelve a acomodar y se arranca cerca del inicio
      cy.layout({ name: "dagre", rankDir: "LR", nodeSep: 50, rankSep: 110, padding: 30, animate: false } as cytoscape.LayoutOptions).run();
      cy.fit(undefined, 30);
      const first = cy.nodes().filter((n) => !n.hasClass("unreach")).sort((a, b) => a.data("map") - b.data("map")).first();
      if (cy.zoom() < 0.7 && first.nonempty()) {
        cy.zoom(0.9);
        cy.center(first);
      }
    });
    return () => {
      alive = false;
      cy.destroy();
      cyRef.current = null;
    };
  }, [shown, links, aid, ctx.assetUrl, env]);

  function zoomBy(f: number) {
    const cy = cyRef.current;
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * f, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  // al elegir un mapa desde la lista lateral, se centra en él
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || sel === null) return;
    const n = cy.$id(`m${sel}`);
    if (n.nonempty() && !n.selected()) {
      cy.nodes().unselect();
      n.select();
      cy.animate({ center: { eles: n } }, { duration: 300 });
    }
  }, [sel]);

  const cur = sel !== null ? maps.get(sel) : null;
  const out = sel !== null ? links.filter((l) => l.from === sel) : [];
  const inc = sel !== null ? links.filter((l) => l.to === sel) : [];
  const [W, H] = data.assets.sprites?.screen ?? [816, 624];

  return (
    <div className="world">
      <div className="world-bar">
        <h2>{t("Mundo")}</h2>
        <span className="muted small">
          {t("{n} mapas", { n: shown.length })}
          {done < shown.length && ` · ${t("dibujando {d}/{n}…", { d: done, n: shown.length })}`}
        </span>
        <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
          <option value="reach">{t("Mapas a los que se llega desde el inicio")}</option>
          <option value="linked">{t("Todos los mapas conectados")}</option>
          <option value="all">{t("Todos los mapas")}</option>
        </select>
        <button className="btn ghost small" onClick={() => cyRef.current?.fit(undefined, 30)}>
          {t("Ajustar")}
        </button>
        <button className="btn ghost small" title={t("Acercar")} onClick={() => zoomBy(1.5)}>
          +
        </button>
        <button className="btn ghost small" title={t("Alejar")} onClick={() => zoomBy(1 / 1.5)}>
          −
        </button>
      </div>
      <div className="world-main">
        <div ref={box} className="world-graph" />
        {cur && (
          <aside className="world-side">
            <h3>{cur.title}</h3>
            <p className="muted small">
              map{String(cur.id).padStart(3, "0")}
              {!cur.reachable && ` · ${t("no se llega desde el inicio")}`}
            </p>
            <div className="world-preview" style={{ aspectRatio: `${W} / ${H}` }}>
              <div style={{ width: W, height: H, transform: `scale(${360 / W})`, transformOrigin: "0 0", position: "relative" }}>
                <RMMapView aid={aid} mapId={cur.id} focus={null} env={env} W={W} H={H} assetUrl={ctx.assetUrl} />
              </div>
            </div>
            <div className="p-row">
              <a className="btn primary small" href={ctx.link("jugar", `map${String(cur.id).padStart(3, "0")}`)}>
                ▶ {t("Jugar desde acá")}
              </a>
              <a className="btn small" href={ctx.link("guion", `map${String(cur.id).padStart(3, "0")}`)}>
                {t("Ver en el guion")}
              </a>
            </div>
            {out.length > 0 && <h4>{t("Lleva a")}</h4>}
            {out.map((l) => (
              <button key={l.to} className="link block" onClick={() => setSel(l.to)}>
                → {maps.get(l.to)?.title} <span className="muted small">×{l.count}</span>
              </button>
            ))}
            {inc.length > 0 && <h4>{t("Se llega desde")}</h4>}
            {inc.map((l) => (
              <button key={l.from} className="link block" onClick={() => setSel(l.from)}>
                ← {maps.get(l.from)?.title} <span className="muted small">×{l.count}</span>
              </button>
            ))}
          </aside>
        )}
      </div>
    </div>
  );
}
