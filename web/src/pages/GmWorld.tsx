// GameMaker: Mundo. Lista de rooms y la room elegida dibujada con sus capas (fondos, tiles, assets, instancias).
// Clic en una instancia para ver su objeto. No se ejecuta nada del juego: es lo que muestra el editor de rooms.
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import type { GmLayer, GmRoom, GmRoomInstance, GmSprite } from "../types";
import { fmt } from "../util";

const TILE_INDEX = 0x7ffff;
const MIRROR = 1 << 28;
const FLIP = 1 << 29;
const ROTATE = 1 << 30;

type Hit = { inst: GmRoomInstance; layer: string; box: [number, number, number, number] };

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

const css = (c: number[] | null | undefined, alpha = 1) =>
  c ? `rgba(${c[0]},${c[1]},${c[2]},${((c[3] ?? 255) / 255) * alpha})` : "transparent";

export default function GmWorld({ room }: { room: string | null }) {
  const { data, aid, link, assetUrl } = useAnalysis();
  const g = data.gamemaker!;
  const [q, setQ] = useState("");
  const order = useMemo(() => {
    const inOrder = new Set(g.room_order);
    return [...g.room_order, ...g.rooms.map((r) => r.name).filter((n) => !inOrder.has(n))];
  }, [g]);
  const sizes = useMemo(() => new Map(g.rooms.map((r) => [r.name, r])), [g]);
  const current = room ?? g.start_room ?? order[0] ?? null;
  const list = order.filter((n) => !q || n.toLowerCase().includes(q.trim().toLowerCase()));
  const canPreview = assetUrl("x") !== null;

  return (
    <div className="gm-world">
      <aside className="gm-world-list">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar room…")} />
        <ol>
          {list.map((n) => (
            <li key={n}>
              <a className={n === current ? "active" : ""} href={link("mundo", n)}>
                <code>{n}</code>
                {n === g.start_room && <span className="pill start">{t("inicio")}</span>}
                <span className="muted small"> {sizes.get(n)?.width}×{sizes.get(n)?.height}</span>
              </a>
            </li>
          ))}
        </ol>
      </aside>
      <section className="gm-world-main">
        {!canPreview ? (
          <Empty>{t("Las vistas previas solo funcionan con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}</Empty>
        ) : current ? (
          <RoomView key={`${aid}/${current}`} name={current} />
        ) : (
          <Empty>{t("El juego no tiene rooms.")}</Empty>
        )}
      </section>
    </div>
  );
}

function RoomView({ name }: { name: string }) {
  const { data, aid, assetUrl } = useAnalysis();
  const g = data.gamemaker!;
  const [room, setRoom] = useState<GmRoom | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number | "fit">("fit");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [showInvisible, setShowInvisible] = useState(true);
  const [showViews, setShowViews] = useState(true);
  const [sel, setSel] = useState<Hit | null>(null);
  const [loading, setLoading] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const hits = useRef<Hit[]>([]);
  const [wrapWidth, setWrapWidth] = useState(0);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWrapWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, [room]);
  const sprites = useMemo(() => new Map(g.sprites.map((s) => [s.name, s])), [g]);

  useEffect(() => {
    setRoom(null);
    setError(null);
    setSel(null);
    fetch(`/api/analyses/${aid}/gmroom?name=${encodeURIComponent(name)}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as GmRoom;
      })
      .then((r) => {
        setRoom(r);
        setHidden(new Set(r.layers.filter((l) => !l.visible).map((l) => l.name)));
      }, (e: Error) => setError(e.message));
  }, [aid, name]);

  // dibujar
  useEffect(() => {
    if (!room || !canvas.current) return;
    let cancelled = false;
    const cv = canvas.current;
    cv.width = Math.max(1, room.width);
    cv.height = Math.max(1, room.height);
    const ctx = cv.getContext("2d")!;
    ctx.imageSmoothingEnabled = false;
    const url = (file: string) => assetUrl(file)!;
    const frameFile = (s: GmSprite, frame: number) =>
      s.file ? `sprites/${s.name}/${((frame % s.frames) + s.frames) % s.frames}.png` : null;
    const byId = new Map(room.instances.map((i) => [i.id, i]));
    setLoading(true);

    (async () => {
      // primero se piden todas las imágenes (en paralelo), después se dibuja en orden
      const need = new Set<string>();
      const visibleLayers = room.layers.filter((l) => !hidden.has(l.name));
      for (const l of visibleLayers) {
        if (l.background) {
          const s = l.background.sprite ? sprites.get(l.background.sprite) : undefined;
          const f = s ? frameFile(s, l.background.frame) : l.background.image;
          if (f) need.add(f);
        }
        if (l.tiles?.file) need.add(l.tiles.file);
        for (const tl of l.assets?.tiles ?? []) if (tl.file) need.add(tl.file);
        for (const sp of l.assets?.sprites ?? []) {
          const s = sp.sprite ? sprites.get(sp.sprite) : undefined;
          const f = s && frameFile(s, sp.frame);
          if (f) need.add(f);
        }
        for (const id of l.instances ?? []) {
          const inst = byId.get(id);
          const s = inst?.sprite ? sprites.get(inst.sprite) : undefined;
          const f = s && frameFile(s, inst!.frame);
          if (f) need.add(f);
        }
      }
      const loaded = new Map<string, HTMLImageElement | null>();
      await Promise.all([...need].map(async (f) => loaded.set(f, await loadImage(url(f)))));
      if (cancelled) return;
      const img = (f: string | null | undefined) => (f ? loaded.get(f) ?? null : null);

      ctx.clearRect(0, 0, cv.width, cv.height);
      if (room.color) {
        ctx.fillStyle = css(room.color);
        ctx.fillRect(0, 0, cv.width, cv.height);
      }
      const newHits: Hit[] = [];

      const drawSprite = (s: GmSprite, frame: number, x: number, y: number, sx: number, sy: number, rot: number, alpha = 1) => {
        const im = img(frameFile(s, frame));
        if (!im) return null;
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.translate(x, y);
        if (rot) ctx.rotate((-rot * Math.PI) / 180); // en GameMaker los grados van en sentido antihorario
        ctx.scale(sx, sy);
        ctx.drawImage(im, -s.origin[0], -s.origin[1]);
        ctx.restore();
        const x0 = x - s.origin[0] * sx;
        const y0 = y - s.origin[1] * sy;
        const x1 = x0 + s.width * sx;
        const y1 = y0 + s.height * sy;
        return [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)] as [number, number, number, number];
      };

      for (const l of visibleLayers) {
        if (l.background && l.background.visible) {
          const b = l.background;
          const s = b.sprite ? sprites.get(b.sprite) : undefined;
          const im = img(s ? frameFile(s, b.frame) : b.image);
          if (!im) {
            if (!b.sprite && !b.image && b.color[3] > 0) {
              ctx.fillStyle = css(b.color);
              ctx.fillRect(0, 0, cv.width, cv.height);
            }
          } else if (b.stretch) {
            ctx.drawImage(im, 0, 0, cv.width, cv.height);
          } else {
            const w = im.width;
            const h = im.height;
            const xs = b.htiled ? Math.floor(l.x % w) - (l.x % w > 0 ? w : 0) : l.x;
            const ys = b.vtiled ? Math.floor(l.y % h) - (l.y % h > 0 ? h : 0) : l.y;
            for (let y = ys; y < (b.vtiled ? cv.height : ys + 1); y += h)
              for (let x = xs; x < (b.htiled ? cv.width : xs + 1); x += w) ctx.drawImage(im, x, y);
          }
        }
        if (l.tiles) {
          const tl = l.tiles;
          const im = img(tl.file);
          if (im && tl.tile && tl.columns) {
            const [tw, th] = tl.tile;
            const [bx, by] = tl.border;
            // dónde está el tile 0 y cuánto se avanza por columna/fila (data.win: con borde; proyecto: la imagen original)
            const [ox, oy] = tl.origin ?? [bx, by];
            const [stx, sty] = tl.step ?? [tw + 2 * bx, th + 2 * by];
            for (let i = 0; i < tl.data.length; i++) {
              const v = tl.data[i];
              const idx = v & TILE_INDEX;
              if (!idx) continue; // el tile 0 es siempre vacío
              const sx = (idx % tl.columns) * stx + ox;
              const sy = Math.floor(idx / tl.columns) * sty + oy;
              const dx = l.x + (i % tl.w) * tw;
              const dy = l.y + Math.floor(i / tl.w) * th;
              if (v & (MIRROR | FLIP | ROTATE)) {
                ctx.save();
                ctx.translate(dx + tw / 2, dy + th / 2);
                if (v & ROTATE) ctx.rotate(Math.PI / 2);
                ctx.scale(v & MIRROR ? -1 : 1, v & FLIP ? -1 : 1);
                ctx.drawImage(im, sx, sy, tw, th, -tw / 2, -th / 2, tw, th);
                ctx.restore();
              } else ctx.drawImage(im, sx, sy, tw, th, dx, dy, tw, th);
            }
          }
        }
        if (l.assets) {
          for (const tl of l.assets.tiles) {
            const im = img(tl.file);
            if (im) ctx.drawImage(im, tl.sx, tl.sy, tl.w, tl.h, tl.x, tl.y, tl.w * tl.scale[0], tl.h * tl.scale[1]);
          }
          for (const sp of l.assets.sprites) {
            const s = sp.sprite ? sprites.get(sp.sprite) : undefined;
            if (s) drawSprite(s, sp.frame, sp.x, sp.y, sp.sx, sp.sy, sp.rot);
          }
        }
        for (const id of l.instances ?? []) {
          const inst = byId.get(id);
          if (!inst) continue;
          if (!inst.visible && !showInvisible) continue;
          const s = inst.sprite ? sprites.get(inst.sprite) : undefined;
          let box = s ? drawSprite(s, inst.frame, inst.x, inst.y, inst.sx, inst.sy, inst.rot, inst.visible ? 1 : 0.45) : null;
          if (!box) {
            // objeto sin sprite (controladores, disparadores…): un marcador como en el editor
            box = [inst.x - 8, inst.y - 8, 16, 16];
            ctx.save();
            ctx.fillStyle = "rgba(167,139,250,.55)";
            ctx.strokeStyle = "#a78bfa";
            ctx.fillRect(...box);
            ctx.strokeRect(box[0] + 0.5, box[1] + 0.5, 15, 15);
            ctx.restore();
          }
          newHits.push({ inst, layer: l.name, box });
        }
      }
      if (showViews)
        for (const v of room.views) {
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.strokeStyle = "#f4d35e";
          ctx.lineWidth = Math.max(1, room.width / 600);
          ctx.strokeRect(v.x + 0.5, v.y + 0.5, v.w, v.h);
          ctx.restore();
        }
      hits.current = newHits;
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [room, hidden, showInvisible, showViews, sprites, assetUrl]);

  if (error) return <div className="banner err">{error}</div>;
  if (!room)
    return (
      <div className="center-msg">
        <div className="spinner" />
      </div>
    );

  // "Ajustar": que entre a lo ancho, agrandando las rooms chicas hasta 3× (pixel art)
  const fit = wrapWidth > 0 ? Math.min(3, (wrapWidth - 4) / room.width) : 1;
  const scale = zoom === "fit" ? Math.max(0.05, fit) : zoom;

  const onClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * room.width;
    const y = ((e.clientY - r.top) / r.height) * room.height;
    // la de arriba es la última que se dibujó
    const hit = [...hits.current].reverse().find((h) => x >= h.box[0] && x <= h.box[0] + h.box[2] && y >= h.box[1] && y <= h.box[1] + h.box[3]);
    setSel(hit ?? null);
  };

  const counts = room.layers.reduce((acc, l) => acc + (l.instances?.length ?? 0), 0);

  return (
    <div className="gm-room">
      <div className="toolbar">
        <h2 style={{ margin: 0 }}>
          {room.name} {room.caption && <span className="muted small">· {room.caption}</span>}
        </h2>
        <span className="muted small">
          {room.width}×{room.height} · {t("{n} instancias", { n: fmt(counts) })}
          {room.persistent && ` · ${t("persistente")}`}
          {room.creation_code && ` · ${t("tiene código de creación")}`}
        </span>
        {loading && <span className="muted small">{t("Cargando imágenes…")}</span>}
        <span className="grow" />
        <select value={String(zoom)} onChange={(e) => setZoom(e.target.value === "fit" ? "fit" : Number(e.target.value))}>
          <option value="fit">{t("Ajustar")}</option>
          {[0.25, 0.5, 1, 2, 3, 4].map((z) => (
            <option key={z} value={z}>
              {z * 100}%
            </option>
          ))}
        </select>
      </div>
      <div className="toolbar gm-layers">
        <span className="muted small">{t("Capas")}:</span>
        {room.layers.map((l) => (
          <label key={`${l.id}-${l.name}`} className="check" title={`${l.type} · depth ${l.depth}`}>
            <input type="checkbox" checked={!hidden.has(l.name)}
              onChange={() => {
                const n = new Set(hidden);
                if (n.has(l.name)) n.delete(l.name);
                else n.add(l.name);
                setHidden(n);
              }} />
            {layerIcon(l)} {l.name}
          </label>
        ))}
        <label className="check">
          <input type="checkbox" checked={showInvisible} onChange={(e) => setShowInvisible(e.target.checked)} />
          {t("Objetos invisibles")}
        </label>
        {room.views.length > 0 && (
          <label className="check">
            <input type="checkbox" checked={showViews} onChange={(e) => setShowViews(e.target.checked)} />
            {t("Vistas (cámara)")}
          </label>
        )}
      </div>
      <div className="gm-room-body">
        <div className="gm-canvas-wrap" ref={wrap}>
          <canvas ref={canvas} onClick={onClick} style={{ width: room.width * scale, height: room.height * scale }} />
          {sel && (
            <div className="gm-sel" style={{
              left: sel.box[0] * scale, top: sel.box[1] * scale, width: Math.max(4, sel.box[2] * scale), height: Math.max(4, sel.box[3] * scale),
            }} />
          )}
        </div>
        <aside className="gm-inspector">
          {sel ? <InstanceInfo hit={sel} /> : <p className="muted small">{t("Hacé clic en una instancia para ver qué objeto es.")}</p>}
          {room.warnings.length > 0 && room.warnings.map((w, i) => <p key={i} className="small warn">{w}</p>)}
        </aside>
      </div>
    </div>
  );
}

function layerIcon(l: GmLayer): string {
  return { background: "🖼", tiles: "▦", instances: "●", assets: "◆" }[l.type] ?? "·";
}

function InstanceInfo({ hit }: { hit: Hit }) {
  const { data, assetUrl, link } = useAnalysis();
  const i = hit.inst;
  const events = data.gamemaker!.objects.find((o) => o.name === i.object)?.events ?? [];
  return (
    <div>
      <h3 style={{ margin: "0 0 6px" }}>
        <code>{i.object ?? "?"}</code>
      </h3>
      {i.sprite && <img className="gm-inspector-img" src={assetUrl(`sprites/${i.sprite}/0.png`)!} alt="" />}
      <table className="table compact">
        <tbody>
          <tr><th>{t("Sprite")}</th><td>{i.sprite ? <code>{i.sprite}</code> : <span className="muted">{t("sin sprite")}</span>}</td></tr>
          <tr><th>{t("Posición")}</th><td>{i.x}, {i.y}</td></tr>
          {(i.sx !== 1 || i.sy !== 1) && <tr><th>{t("Escala")}</th><td>{i.sx} × {i.sy}</td></tr>}
          {i.rot !== 0 && <tr><th>{t("Rotación")}</th><td>{i.rot}°</td></tr>}
          {i.frame !== 0 && <tr><th>{t("Cuadro")}</th><td>{i.frame}</td></tr>}
          <tr><th>{t("Capa")}</th><td>{hit.layer}</td></tr>
          <tr><th>{t("Id")}</th><td>{i.id}</td></tr>
          {!i.visible && <tr><th /><td className="muted">{t("El objeto es invisible: no se ve al jugar.")}</td></tr>}
          {i.creation_code && <tr><th /><td className="muted">{t("Tiene código de creación propio.")}</td></tr>}
        </tbody>
      </table>
      {events.length > 0 ? (
        <p className="small">
          {t("Eventos:")}{" "}
          {events.map((e) => (
            <a key={e} className="gm-event" href={link("codigo", `gml_Object_${i.object}_${e}`)}>
              <code>{e}</code>
            </a>
          ))}
        </p>
      ) : (
        <p className="muted small">{t("El objeto no tiene eventos con código.")}</p>
      )}
    </div>
  );
}
