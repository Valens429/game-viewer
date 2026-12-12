// GameMaker: dibuja una room con sus capas (fondos, tiles, assets, instancias) en un canvas.
// Lo usan Mundo (explorador de rooms) y Jugar (la room como escenario). No ejecuta nada del juego.
import type { GmRoom, GmRoomInstance, GmSprite } from "./types";

const TILE_INDEX = 0x7ffff;
const MIRROR = 1 << 28;
const FLIP = 1 << 29;
const ROTATE = 1 << 30;

export type Hit = { inst: GmRoomInstance; layer: string; box: [number, number, number, number] };
export type DrawOpts = { hidden: Set<string>; showInvisible: boolean; showViews: boolean; isCancelled: () => boolean };

const images = new Map<string, Promise<HTMLImageElement | null>>();
export function loadImage(url: string): Promise<HTMLImageElement | null> {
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

export const css = (c: number[] | null | undefined, alpha = 1) =>
  c ? `rgba(${c[0]},${c[1]},${c[2]},${((c[3] ?? 255) / 255) * alpha})` : "transparent";

/** Dibuja la room y devuelve las cajas de sus instancias (la última es la de más arriba); null si se canceló. */
export async function renderGmRoom(
  cv: HTMLCanvasElement,
  room: GmRoom,
  sprites: Map<string, GmSprite>,
  assetUrl: (p: string) => string | null,
  opts: DrawOpts,
): Promise<Hit[] | null> {
  cv.width = Math.max(1, room.width);
  cv.height = Math.max(1, room.height);
  const ctx = cv.getContext("2d")!;
  ctx.imageSmoothingEnabled = false;
  const url = (file: string) => assetUrl(file)!;
  const frameFile = (s: GmSprite, frame: number) =>
    s.file ? `sprites/${s.name}/${((frame % s.frames) + s.frames) % s.frames}.png` : null;
  const byId = new Map(room.instances.map((i) => [i.id, i]));
  // primero se piden todas las imágenes (en paralelo), después se dibuja en orden
  const need = new Set<string>();
  const visibleLayers = room.layers.filter((l) => !opts.hidden.has(l.name));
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
  if (opts.isCancelled()) return null;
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
      if (!inst.visible && !opts.showInvisible) continue;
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
  if (opts.showViews)
    for (const v of room.views) {
      ctx.save();
      ctx.setLineDash([6, 4]);
      ctx.strokeStyle = "#f4d35e";
      ctx.lineWidth = Math.max(1, room.width / 600);
      ctx.strokeRect(v.x + 0.5, v.y + 0.5, v.w, v.h);
      ctx.restore();
    }
  return newHits;
}
