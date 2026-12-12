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

function FrameView({ index }: { index: number }) {
  const { aid, assetUrl } = useAnalysis();
  const [view, setView] = useState<CfFrame | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [boxes, setBoxes] = useState(true);
  const [showHidden, setShowHidden] = useState(false);
  const [sel, setSel] = useState<CfInstance | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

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
    cv.width = Math.max(1, view.width);
    cv.height = Math.max(1, view.height);
    const ctx = cv.getContext("2d")!;
    (async () => {
      const shown = view.instances.filter((i) => !hidden.has(i.layer) && (showHidden || !i.hidden));
      const files = [...new Set(shown.map((i) => i.image).filter((f): f is string => !!f))];
      const loaded = new Map(await Promise.all(files.map(async (f) => [f, await loadImage(assetUrl(f)!)] as const)));
      if (cancelled) return;
      ctx.clearRect(0, 0, cv.width, cv.height);
      const [r, g, b] = view.background;
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(0, 0, cv.width, cv.height);
      for (const layer of [...new Set(shown.map((x) => x.layer))].sort((a, b) => a - b)) {
        for (const i of shown.filter((x) => x.layer === layer)) {
          const w = i.w ?? 24;
          const h = i.h ?? 24;
          const img = i.image ? loaded.get(i.image) : null;
          if (img) ctx.drawImage(img, i.x, i.y);
          else if (i.text) {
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
    })();
    return () => {
      cancelled = true;
    };
  }, [view, hidden, boxes, showHidden, sel, assetUrl]);

  const onClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!view) return;
    const r = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - r.left) * view.width) / r.width;
    const y = ((e.clientY - r.top) * view.height) / r.height;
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
