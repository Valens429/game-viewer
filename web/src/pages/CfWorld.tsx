// Clickteam Fusion: Mundo. Lista de frames y el frame elegido dibujado con sus objetos (imágenes, textos, marcadores).
// No se ejecuta nada del juego: es lo que muestra el editor de frames.
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import type { CfFrame, CfInstance } from "../types";
import { fmt } from "../util";

const images = new Map<string, Promise<HTMLImageElement | null>>();
function loadImage(url: string): Promise<HTMLImageElement | null> {
  let p = images.get(url);
  if (!p) {
    p = new Promise((res) => {
      const im = new Image();
      im.onload = () => res(im);
      im.onerror = () => res(null);
      im.src = url;
    });
    images.set(url, p);
  }
  return p;
}

export default function CfWorld({ frame }: { frame: string | null }) {
  const { data, link } = useAnalysis();
  const c = data.clickteam!;
  const [q, setQ] = useState("");
  const current = frame !== null && c.frames[Number(frame)] ? Number(frame) : 0;
  const list = c.frames.filter((f) => !q || f.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="gm-world">
      <aside className="gm-world-list">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar frame…")} />
        <ol>
          {list.map((f) => (
            <li key={f.index}>
              <a className={f.index === current ? "active" : ""} href={link("mundo", String(f.index))}>
                <span className="muted small">{f.index + 1}. </span>
                {f.name}
                <span className="muted small"> {f.width}×{f.height}</span>
              </a>
            </li>
          ))}
        </ol>
      </aside>
      <div className="gm-world-main">{c.frames.length ? <FrameView key={current} index={current} /> : <Empty>{t("El juego no tiene frames.")}</Empty>}</div>
    </div>
  );
}

type PathData = NonNullable<CfInstance["path"]>;

/** Dónde está un objeto (respecto a su sitio) `t` segundos después de empezar su camino. La velocidad de Fusion (0-100) se
 *  aproxima a `velocidad × 6` px/s; la pausa viene en centésimas de segundo. */
function pathOffset(p: PathData, t: number): [number, number] {
  const segs = p.steps.map((s) => ({ s, move: s.length / Math.max(1, (s.speed || p.speed || 50) * 6), pause: s.pause / 100 }));
  const total = segs.reduce((a, g) => a + g.move + g.pause, 0);
  if (total <= 0) return [0, 0];
  let tt = t;
  let reversed = false;
  if (p.loop) tt = tt % total;
  else if (p.reverse) { const c = tt % (total * 2); reversed = c > total; tt = reversed ? total * 2 - c : c; }
  else tt = Math.min(tt, total);
  let x = 0, y = 0;
  for (const g of segs) {
    if (tt <= 0) break;
    const f = Math.min(1, g.move > 0 ? tt / g.move : 1);
    x += g.s.dx * f; y += g.s.dy * f;
    tt -= g.move + g.pause;
  }
  return [x, y];
}

function FrameView({ index }: { index: number }) {
  const { aid, assetUrl } = useAnalysis();
  const [view, setView] = useState<CfFrame | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [boxes, setBoxes] = useState(true);
  const [showHidden, setShowHidden] = useState(false);
  const [outside, setOutside] = useState(true);
  const [sel, setSel] = useState<CfInstance | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [playing, setPlaying] = useState(false);
  const [clock, setClock] = useState(0); // segundos desde que se pulsó "Ejecutar"
  const pathObjs = useMemo(() => (view?.instances ?? []).filter((i) => i.path && i.path.steps.length), [view]);
  const offsets = useMemo(() => {
    const m = new Map<number, [number, number]>();
    if (!playing) return m;
    for (const i of pathObjs) m.set(i.id, pathOffset(i.path!, clock));
    return m;
  }, [playing, clock, pathObjs]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    const t0 = performance.now();
    const loop = (now: number) => {
      setClock((now - t0) / 1000);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [playing]);
  const images = useRef(new Map<string, HTMLImageElement>());

  // el área que se dibuja: el marco del juego, o todo lo que hay colocado aunque quede fuera de él
  const bounds = useMemo(() => {
    if (!view) return { x0: 0, y0: 0, w: 1, h: 1 };
    let x0 = 0, y0 = 0, x1 = view.width, y1 = view.height;
    if (outside) {
      const CAP = 1200;
      for (const i of view.instances) {
        if (hidden.has(i.layer) || (!showHidden && i.hidden)) continue;
        x0 = Math.min(x0, i.x); y0 = Math.min(y0, i.y);
        x1 = Math.max(x1, i.x + (i.w ?? 24)); y1 = Math.max(y1, i.y + (i.h ?? 24));
      }
      x0 = Math.max(x0, -CAP); y0 = Math.max(y0, -CAP);
      x1 = Math.min(x1, view.width + CAP); y1 = Math.min(y1, view.height + CAP);
      if (x0 < 0 || y0 < 0 || x1 > view.width || y1 > view.height) { x0 -= 16; y0 -= 16; x1 += 16; y1 += 16; }
    }
    return { x0: Math.floor(x0), y0: Math.floor(y0), w: Math.ceil(x1 - x0), h: Math.ceil(y1 - y0) };
  }, [view, outside, hidden, showHidden]);

  useEffect(() => {
    fetch(`/api/analyses/${aid}/cfframe?index=${index}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as CfFrame;
      })
      .then(setView, (e: Error) => setError(e.message));
  }, [aid, index]);

  useEffect(() => {
    if (!view || !canvas.current) return;
    let cancelled = false;
    const cv = canvas.current;
    const { x0, y0, w: cw, h: ch } = bounds;
    cv.width = Math.max(1, cw);
    cv.height = Math.max(1, ch);
    const ctx = cv.getContext("2d")!;
    ctx.setTransform(1, 0, 0, 1, -x0, -y0);
    (async () => {
      const shown = view.instances.filter((i) => !hidden.has(i.layer) && (showHidden || !i.hidden));
      const files = [...new Set(shown.flatMap((i) => [i.image, ...(i.digits ?? [])]).filter((f): f is string => !!f))];
      const need = files.filter((f) => !images.current.has(f));
      if (need.length) for (const [f, im] of await Promise.all(need.map(async (f) => [f, await loadImage(assetUrl(f)!)] as const))) if (im) images.current.set(f, im);
      const loaded = images.current;
      if (cancelled) return;
      ctx.clearRect(x0, y0, cv.width, cv.height);
      if (outside) {
        ctx.fillStyle = "#2a2f3a";
        ctx.fillRect(x0, y0, cv.width, cv.height);
      }
      const [r, g, b] = view.background;
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(0, 0, view.width, view.height);
      for (const layer of [...new Set(shown.map((x) => x.layer))].sort((a, b) => a - b)) {
        for (const i0 of shown.filter((x) => x.layer === layer)) {
          const o = offsets.get(i0.id);
          const i = o ? { ...i0, x: i0.x + o[0], y: i0.y + o[1] } : i0;
          const w = i.w ?? 24;
          const h = i.h ?? 24;
          const img = i.image ? loaded.get(i.image) : null;
          if (img) ctx.drawImage(img, i.x, i.y);
          else if (i.digits) {
            let dx = i.x;
            for (const f of i.digits) {
              const g = loaded.get(f);
              if (g) { ctx.drawImage(g, dx, i.y); dx += g.width; }
            }
          } else if (i.ext) {
            const f = i.ext_font ?? [13, "Tahoma"];
            if (i.ext === "button") {
              ctx.fillStyle = "#e1e1e1";
              ctx.fillRect(i.x, i.y, w, h);
              ctx.strokeStyle = "#adadad";
              ctx.strokeRect(i.x + 0.5, i.y + 0.5, w - 1, h - 1);
              ctx.fillStyle = "#000";
              ctx.font = `${f[0]}px "${f[1]}", Tahoma, sans-serif`;
              ctx.textBaseline = "middle";
              ctx.textAlign = "center";
              ctx.fillText(i.caption ?? "", i.x + w / 2, i.y + h / 2, w - 6);
              ctx.textAlign = "left";
            } else {
              ctx.fillStyle = "#fff";
              ctx.fillRect(i.x, i.y, w, h);
              ctx.strokeStyle = "#7a7a7a";
              ctx.strokeRect(i.x + 0.5, i.y + 0.5, w - 1, h - 1);
            }
          } else if (i.text) {
            const col = i.color ?? [255, 255, 255];
            ctx.fillStyle = `rgb(${col[0]},${col[1]},${col[2]})`;
            const f = i.font;
            const size = f?.size ?? 16;
            ctx.font = `${f?.italic ? "italic " : ""}${f?.bold ? "bold " : ""}${size}px "${f?.face ?? "Tahoma"}", Tahoma, sans-serif`;
            ctx.textBaseline = "top";
            ctx.textAlign = i.align === 1 ? "center" : i.align === 2 ? "right" : "left";
            const tx = i.align === 1 ? i.x + w / 2 : i.align === 2 ? i.x + w : i.x;
            i.text.split(/\r?\n/).slice(0, 40).forEach((ln, n) => ctx.fillText(ln, tx, i.y + n * Math.round(size * 1.21), w));
            ctx.textAlign = "left";
          } else if (boxes) {
            ctx.strokeStyle = "rgba(232,162,58,.9)";
            ctx.setLineDash([4, 3]);
            ctx.strokeRect(i.x + 0.5, i.y + 0.5, w, h);
            ctx.setLineDash([]);
            ctx.fillStyle = "rgba(232,162,58,.9)";
            ctx.font = "11px sans-serif";
            ctx.textBaseline = "top";
            ctx.fillText(i.name ?? i.type ?? "?", i.x + 3, i.y + 3, Math.max(20, w - 6));
          }
          if (sel && sel.id === i.id) {
            ctx.strokeStyle = "#fff";
            ctx.lineWidth = 2;
            ctx.strokeRect(i.x, i.y, w, h);
            ctx.lineWidth = 1;
          }
        }
      }
      if (outside) {  // el marco del juego: lo de fuera no se ve al jugar
        ctx.strokeStyle = "rgba(232,162,58,.9)";
        ctx.lineWidth = 2;
        ctx.setLineDash([8, 5]);
        ctx.strokeRect(0, 0, view.width, view.height);
        ctx.setLineDash([]);
        ctx.lineWidth = 1;
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [view, hidden, boxes, showHidden, outside, bounds, sel, assetUrl, offsets]);

  const onClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!view) return;
    const r = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - r.left) * bounds.w) / r.width + bounds.x0;
    const y = ((e.clientY - r.top) * bounds.h) / r.height + bounds.y0;
    const hit = [...view.instances].reverse().find((i) => !hidden.has(i.layer) && (showHidden || !i.hidden) && x >= i.x && x <= i.x + (i.w ?? 24) && y >= i.y && y <= i.y + (i.h ?? 24));
    setSel(hit ?? null);
  };

  const counts = useMemo(() => {
    const m = new Map<number, number>();
    view?.instances.forEach((i) => m.set(i.layer, (m.get(i.layer) ?? 0) + 1));
    return m;
  }, [view]);

  if (error) return <div className="banner err">{error}</div>;
  if (!view) return <Empty>{t("Cargando…")}</Empty>;
  return (
    <div className="gm-room">
      <div className="gm-room-head">
        <h2>{view.name}</h2>
        <span className="muted small">{view.width}×{view.height} · {t("{n} objetos", { n: fmt(view.instances.length) })}</span>
      </div>
      <div className="toolbar">
        {view.layers.map((l, n) => (
          <label key={n} className="check">
            <input
              type="checkbox"
              checked={!hidden.has(n)}
              onChange={() => setHidden((h) => { const s = new Set(h); s.has(n) ? s.delete(n) : s.add(n); return s; })}
            />{" "}
            {l.name} <span className="muted">({counts.get(n) ?? 0})</span>
          </label>
        ))}
        {view.instances.some((i) => i.hidden) && (
          <label className="check" title={t("El frame los esconde al empezar y los eventos los muestran después")}>
            <input type="checkbox" checked={showHidden} onChange={() => setShowHidden(!showHidden)} /> {t("Mostrar los que empiezan ocultos")}{" "}
            <span className="muted">({view.instances.filter((i) => i.hidden).length})</span>
          </label>
        )}
        <label className="check" title={t("Muestra lo que está colocado fuera del marco del juego (logros, contadores, objetos escondidos)")}>
          <input type="checkbox" checked={outside} onChange={() => setOutside(!outside)} /> {t("Ver fuera del marco")}
        </label>
        {pathObjs.length > 0 && (
          <button
            className="btn"
            title={t("Mueve los objetos que tienen un Path Movement por su camino (la velocidad es aproximada)")}
            onClick={() => { setClock(0); setPlaying(!playing); }}
          >
            {playing ? t("■ Detener movimiento") : t("▶ Generar Path Movement")} ({pathObjs.length})
          </button>
        )}
        <label className="check">
          <input type="checkbox" checked={boxes} onChange={() => setBoxes(!boxes)} /> {t("Marcar objetos sin imagen")}
        </label>
      </div>
      <div className="gm-room-body">
        <div className="gm-canvas-wrap">
          <canvas ref={canvas} onClick={onClick} style={{ maxWidth: "100%", height: "auto" }} />
        </div>
        <aside className="gm-inst card">
          {sel ? (
            <>
              <h3>{sel.name ?? t("Objeto")}</h3>
              <p className="muted small">{sel.type} · {t("posición")} {sel.x}, {sel.y}{sel.w ? ` · ${sel.w}×${sel.h}` : ""}</p>
              {sel.hidden && <p className="muted small">{t("Empieza oculto: el frame lo esconde al empezar.")}</p>}
              {sel.image && <p className="small"><code>{sel.image}</code></p>}
              {sel.text && <pre className="small" style={{ whiteSpace: "pre-wrap" }}>{sel.text}</pre>}
            </>
          ) : (
            <p className="muted small">{t("Hacé clic en un objeto para ver sus datos.")}</p>
          )}
        </aside>
      </div>
    </div>
  );
}
