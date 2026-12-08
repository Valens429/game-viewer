// Calcula la disposición del mapa en segundo plano para no congelar la página.
// Usa cytoscape sin dibujar (headless) con el layout dagre, y devuelve las posiciones.

import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";

cytoscape.use(dagre);

export type LayoutRequest = {
  id: number;
  nodes: { id: string; w: number; h: number }[];
  edges: { id: string; source: string; target: string }[];
  dir: "TB" | "LR";
};

export type LayoutResponse = {
  id: number;
  positions: Record<string, { x: number; y: number }>;
  ms: number;
  w?: number;
  h?: number;
  error?: string;
};

self.onmessage = (ev: MessageEvent<LayoutRequest>) => {
  const { id, nodes, edges, dir } = ev.data;
  const t0 = performance.now();
  try {
    const cy = cytoscape({
      headless: true,
      styleEnabled: true,
      elements: [
        ...nodes.map((n) => ({ data: { id: n.id, w: n.w, h: n.h } })),
        ...edges.map((e) => ({ data: { id: e.id, source: e.source, target: e.target } })),
      ],
      style: [{ selector: "node", style: { width: "data(w)", height: "data(h)" } }],
    });
    const big = nodes.length > 3000;
    const opts = {
      name: "dagre",
      rankDir: dir,
      nodeSep: 34,
      rankSep: 64,
      edgeSep: 14,
      // network-simplex da mejores resultados pero es lento en grafos enormes
      ranker: big ? "tight-tree" : "network-simplex",
      animate: false,
      fit: false,
    } as cytoscape.LayoutOptions;
    // Cada pedazo desconectado se acomoda por separado y después se ubican en filas
    // (si no, dagre los pone todos en una sola fila larguísima).
    const comps = cy.elements().components().map((c) => {
      c.layout(opts).run();
      return { c, bb: c.boundingBox() };
    });
    comps.sort((a, b) => b.bb.h * b.bb.w - a.bb.h * a.bb.w);
    const GAP = 60;
    const area = comps.reduce((s, x) => s + (x.bb.w + GAP) * (x.bb.h + GAP), 0);
    const rowMax = Math.max(comps[0]?.bb.w ?? 0, Math.sqrt(area) * 1.6);
    let x = 0, y = 0, rowH = 0;
    for (const { c, bb } of comps) {
      if (x > 0 && x + bb.w > rowMax) {
        x = 0;
        y += rowH + GAP;
        rowH = 0;
      }
      const dx = x - bb.x1, dy = y - bb.y1;
      c.nodes().forEach((n) => {
        const p = n.position();
        n.position({ x: p.x + dx, y: p.y + dy });
      });
      x += bb.w + GAP;
      rowH = Math.max(rowH, bb.h);
    }
    const positions: Record<string, { x: number; y: number }> = {};
    cy.nodes().forEach((n) => {
      const p = n.position();
      positions[n.id()] = { x: p.x, y: p.y };
    });
    const bb = cy.elements().boundingBox();
    cy.destroy();
    (self as unknown as Worker).postMessage({
      id, positions, ms: performance.now() - t0, w: bb.w, h: bb.h,
    } satisfies LayoutResponse);
  } catch (err) {
    (self as unknown as Worker).postMessage({ id, positions: {}, ms: 0, error: String(err) } satisfies LayoutResponse);
  }
};
