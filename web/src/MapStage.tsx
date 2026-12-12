// Jugar: la room (GameMaker) o el mapa (RPG Maker) como escenario. Lo que el jugador puede activar se marca encima
// (aro pulsante) y se elige tocándolo, en vez de una lista de botones. La cámara
// se mueve arrastrando el fondo y la rueda hace zoom. Lo que no se puede ubicar queda en un panel.
// No se ejecuta nada del juego: tocar algo solo elige qué evento recorre el simulador.
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "./i18n";
import type { Box, Opt, Scene } from "./mapScenes";
import type { BodyChoice } from "./types";

type Marker = { key: string; box: Box; opts: Opt[] };

const ICON: Record<string, string> = { action: "💬", collision: "✋", input: "⌨", timer: "⏱", other: "✦", auto: "⟳" };
const eventName = (c: BodyChoice) => c.ref?.label ?? c.text.replace(/^[^:]*:\s*/, "");
const isAuto = (o: Opt) => o.c.ref?.trigger === "auto";
const optIcon = (o: Opt) => (o.ok === false ? "🔒" : ICON[o.c.ref?.trigger ?? "other"] ?? ICON.other);

/** Lo que se recuerda de cada escena entre un evento y el siguiente. */
export type MapMemory = Map<string, { zoom: number; pan: [number, number] }>;

/** Junta los aros que caerían uno encima de otro (dos cosas en el mismo lugar): un solo aro con menú. */
function groupMarkers(markers: Marker[], scale: number, min: number): Marker[] {
  const center = ([x, y, w, h]: Box) => [(x + w / 2) * scale, (y + h / 2) * scale];
  const groups: Marker[] = [];
  for (const m of markers) {
    const [cx, cy] = center(m.box);
    const g = groups.find((g) => {
      const [gx, gy] = center(g.box);
      return Math.hypot(cx - gx, cy - gy) < Math.max(1, min);
    });
    if (g) g.opts.push(...m.opts.filter((o) => !g.opts.some((x) => x.c.id === o.c.id)));
    else groups.push({ ...m, opts: [...m.opts] });
  }
  return groups;
}

export default function MapStage({
  scene, choices, box, memory, onChoose, onList,
}: {
  scene: Scene;
  choices: Opt[];
  box: { w: number; h: number };
  memory: MapMemory;
  onChoose: (c: BodyChoice) => void;
  onList: () => void; // volver a la lista completa de opciones
}) {
  const [hits, setHits] = useState<Map<number, Box> | null>(null);
  const [open, setOpen] = useState<string | null>(null); // marcador con el mini-menú abierto
  const [hover, setHover] = useState<string | null>(null);
  const [panel, setPanel] = useState(false);
  const [q, setQ] = useState("");
  const [lit, setLit] = useState<string | null>(null); // opción señalada en el panel: se resalta en el mapa
  const canvas = useRef<HTMLCanvasElement>(null);
  const saved = memory.get(scene.key);
  const [zoom, setZoom] = useState(saved?.zoom ?? 1);
  const [pan, setPan] = useState<[number, number]>(saved?.pan ?? [0, 0]);
  const [dragging, setDragging] = useState(false);
  const gesture = useRef<{ x: number; y: number; from: [number, number]; moved: boolean } | null>(null);
  const stage = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setOpen(null);
    setHover(null);
    setLit(null);
  }, [scene.key]);

  useEffect(() => {
    memory.set(scene.key, { zoom, pan });
  }, [memory, scene.key, zoom, pan]);

  useEffect(() => {
    if (!canvas.current) return;
    let cancelled = false;
    scene.draw(canvas.current, () => cancelled).then((h) => h && !cancelled && setHits(h));
    return () => {
      cancelled = true;
    };
  }, [scene]);

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(null);
      setPanel(false);
      setLit(null);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);

  const [showLocked, setShowLocked] = useState(false);
  const nLocked = choices.filter((x) => x.ok === false).length;
  // como en la lista: los bloqueados (su condición no se cumple) se pueden mostrar y forzar
  const visible = useMemo(() => choices.filter((x) => showLocked || x.ok !== false), [choices, showLocked]);
  // un marcador por instancia, con las opciones de su objeto; las "auto" (Step, Draw) corren solas: no se marcan
  const { markers, loose } = useMemo(() => {
    const markers = new Map<string, Marker>();
    const placed = new Set<string>();
    for (const o of visible) {
      const ref = o.c.ref;
      if (!ref) continue;
      for (const ins of ref.instances) {
        if (ins.id == null || ins.x == null || ins.y == null) continue;
        const key = `${ref.object}#${ins.id}`;
        let m = markers.get(key);
        if (!m) {
          m = { key, box: hits?.get(ins.id) ?? scene.boxOf({ x: ins.x, y: ins.y }), opts: [] };
          markers.set(key, m);
        }
        m.opts.push(o);
        placed.add(o.c.id);
      }
    }
    return { markers: [...markers.values()], loose: visible.filter((o) => !placed.has(o.c.id)) };
  }, [visible, hits, scene]);

  const fit = Math.max(0.05, Math.min((box.w - 24) / scene.width, (box.h - 24) / scene.height, 4));
  const scale = fit * zoom;
  const rw = scene.width * scale, rh = scene.height * scale;
  const origin = [(box.w - rw) / 2 + pan[0], (box.h - rh) / 2 + pan[1]]; // esquina de la room en el escenario
  const clampPan = ([x, y]: [number, number], z: number): [number, number] => {
    const lx = Math.max(0, (scene.width * fit * z + box.w) / 2 - 80), ly = Math.max(0, (scene.height * fit * z + box.h) / 2 - 80);
    return [Math.max(-lx, Math.min(lx, x)), Math.max(-ly, Math.min(ly, y))];
  };
  /** Zoom dejando quieto el punto (dx, dy), medido desde el centro del escenario. */
  const zoomAt = (factor: number, dx = 0, dy = 0) => {
    const z = Math.max(0.5, Math.min(8, zoom * factor));
    setZoom(z);
    setPan(clampPan([dx - ((dx - pan[0]) * z) / zoom, dy - ((dy - pan[1]) * z) / zoom], z));
  };
  const grouped = groupMarkers(markers, scale, scene.merge(scale));

  // arrastrar el fondo mueve la cámara
  const down = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    stage.current!.setPointerCapture(e.pointerId);
    gesture.current = { x: e.clientX, y: e.clientY, from: pan, moved: false };
  };
  const move = (e: React.PointerEvent) => {
    const g = gesture.current;
    if (!g) return;
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (!g.moved && Math.hypot(dx, dy) < 4) return;
    g.moved = true;
    setDragging(true);
    setPan(clampPan([g.from[0] + dx, g.from[1] + dy], zoom));
  };
  const up = () => {
    gesture.current = null;
    setDragging(false);
  };
  const pick = (c: BodyChoice) => {
    setOpen(null);
    onChoose(c);
  };
  const ql = q.trim().toLowerCase();
  const rows = (ql ? visible.filter((o) => o.c.text.toLowerCase().includes(ql)) : visible);
  const byObject = new Map<string, Opt[]>();
  for (const o of rows) {
    const k = o.c.ref?.object ?? o.c.text.split(":")[0];
    byObject.set(k, [...(byObject.get(k) ?? []), o]);
  }
  const nAuto = visible.filter((o) => o.c.ref?.trigger === "auto").length;
  // el panel va del lado con menos marcas, para no tapar lo que resalta
  const onRight = markers.filter((m) => m.box[0] + m.box[2] / 2 > scene.width / 2).length > markers.length / 2;

  // el menú se abre hacia donde hay lugar: debajo si está arriba del todo, y sin salirse por los costados
  const placeFor = ([x, y, w]: Box, n: number) => {
    const cx = origin[0] + (x + w / 2) * scale;
    const side = cx < 120 ? "at-left" : box.w - cx < 120 ? "at-right" : "";
    return `${origin[1] + y * scale < 40 + 30 * n ? "below" : ""} ${side}`;
  };
  const menu = (opts: Opt[], place: string) => (
    <div className={`map-pop ${place}`} onClick={(e) => e.stopPropagation()}>
      {[...new Set(opts.map((o) => o.c.ref!.object))].map((obj) => (
        <div key={obj} className="map-panel-group">
          <b>{obj}</b>
          {opts.filter((o) => o.c.ref!.object === obj).map((o) => (
            <button key={o.c.id} className={`map-pop-item ${isAuto(o) || o.ok === false ? "dim" : ""}`} title={o.ok === false ? o.c.cond ?? "" : undefined} onClick={() => pick(o.c)}>{optIcon(o)} {eventName(o.c)}</button>
          ))}
        </div>
      ))}
    </div>
  );
  const at = ([x, y, w, h]: Box, pad: number) => ({
    left: x * scale - pad, top: y * scale - pad, width: Math.max(w * scale, 18) + pad * 2, height: Math.max(h * scale, 18) + pad * 2,
  });

  return (
    <div ref={stage} className={`map-stage ${dragging ? "dragging" : ""}`} onClick={() => setOpen(null)}
      onPointerDown={(e) => !(e.target as HTMLElement).closest("button, input, .map-pop, .map-stage-panel, .map-stage-bar") && down(e)}
      onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      onWheel={(e) => {
        if ((e.target as HTMLElement).closest(".map-pop, .map-stage-panel")) return;
        const r = e.currentTarget.getBoundingClientRect();
        zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2);
      }}>
      <div className="map-stage-room" style={{ width: rw, height: rh, left: origin[0], top: origin[1] }}>
        <canvas ref={canvas} style={{ width: "100%", height: "100%", imageRendering: "pixelated" }} />
        {grouped.map((m) => {
          const main = m.opts.find((o) => !isAuto(o) && o.ok !== false) ?? m.opts[0];
          const quiet = m.opts.every((o) => isAuto(o) || o.ok === false); // solo automáticos o bloqueados: sin pulso
          const shown = !dragging && (hover === m.key || open === m.key);
          const on = shown || m.opts.some((o) => o.c.id === lit);
          const place = placeFor(m.box, m.opts.length);
          return (
            <div key={m.key} className={`map-marker-wrap ${on ? "top" : ""}`} style={at(m.box, 6)}>
              <button className={`map-marker ${on ? "on" : ""} ${quiet ? "quiet" : ""}`}
                aria-label={m.opts.map((o) => o.c.text).join(", ")}
                aria-expanded={m.opts.length > 1 ? open === m.key : undefined}
                onMouseEnter={() => setHover(m.key)} onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(m.key)} onBlur={() => setHover(null)}
                onClick={(e) => {
                  e.stopPropagation();
                  if (m.opts.length === 1) pick(m.opts[0].c);
                  else setOpen(open === m.key ? null : m.key);
                }}>
                <span className="map-marker-icon">{optIcon(main)}</span>
                {m.opts.length > 1 && <span className="map-marker-count">{m.opts.length}</span>}
              </button>
              {shown && open !== m.key && (
                <div className={`map-tip ${place}`}>
                  {m.opts.map((o) => <div key={o.c.id}>{o.c.ref!.object}: {eventName(o.c)}</div>)}
                </div>
              )}
              {open === m.key && menu(m.opts, place)}
            </div>
          );
        })}
      </div>

      <div className="map-zoom" onClick={(e) => e.stopPropagation()}>
        <button className="btn ghost small" onClick={() => zoomAt(1.25)} aria-label={t("Acercar")} title={t("Acercar")}>+</button>
        <button className="btn ghost small" onClick={() => zoomAt(1 / 1.25)} aria-label={t("Alejar")} title={t("Alejar")}>−</button>
        <button className="btn ghost small" onClick={() => { setZoom(1); setPan([0, 0]); }} title={t("Ajustar")}>⤢</button>
      </div>

      <div className="map-stage-bar" onClick={(e) => e.stopPropagation()}>
        <span className="map-hint">{t("Tocá lo marcado para activarlo")}</span>
        <span className="grow" />
        <button className="btn ghost small" onClick={onList}>☰ {t("Ver como lista")}</button>
        {nLocked > 0 && (
          <button className={`btn ghost small ${showLocked ? "on" : ""}`} aria-pressed={showLocked} onClick={() => setShowLocked(!showLocked)}>
            🔒 {t("{n} bloqueados", { n: nLocked })}
          </button>
        )}
        <button className="btn ghost small" onClick={() => setPanel(!panel)}>
          {panel ? "▾" : "▸"} {t("Todos los eventos ({n})", { n: visible.length })}
          {loose.length > 0 && ` · ${t("{n} sin ubicar", { n: loose.length })}`}
          {nAuto > 0 && ` · ${t("{n} automáticos", { n: nAuto })}`}
        </button>
      </div>
      {panel && (
        <div className={`map-stage-panel ${onRight ? "left" : ""}`} onClick={(e) => e.stopPropagation()}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar evento…")} />
          {nAuto > 0 && <p className="muted small">{t("Los automáticos (Step, Draw) tienen la marca sin pulso; van al final de cada grupo.")}</p>}
          {[...byObject.entries()].map(([obj, list]) => (
            <div key={obj} className="map-panel-group">
              <b>{obj}</b>
              {[...list].sort((a, b) => Number(a.c.ref?.trigger === "auto") - Number(b.c.ref?.trigger === "auto")).map((o) => (
                <button key={o.c.id} className={`map-pop-item ${isAuto(o) || o.ok === false ? "dim" : ""}`} title={o.ok === false ? o.c.cond ?? "" : undefined} onClick={() => pick(o.c)}
                  onMouseEnter={() => setLit(o.c.id)} onMouseLeave={() => setLit(null)}
                  onFocus={() => setLit(o.c.id)} onBlur={() => setLit(null)}>
                  {optIcon(o)} {eventName(o.c)}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
