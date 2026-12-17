// Dibuja un mapa de RPG Maker (XP o MV/MZ) en un canvas, como se ve en el juego pero quieto:
// tiles, autotiles, panorama y los sprites de los eventos según la página activa.
import { useEffect, useRef, useState } from "react";
import { evalBool, type Env } from "./pyeval";

export type RMPage = {
  cond: string | null;
  char: string | null;
  single: boolean;
  obj: boolean;
  index: number;
  dir: number;
  pattern: number;
  tile: number;
  opacity: number;
  blend?: number;
  priority: number;
};
export type RMEvent = { id: number; name: string; x: number; y: number; pages: RMPage[] };
export type RMMap = {
  id: number;
  name: string;
  engine: "XP" | "MV";
  tile: number;
  width: number;
  height: number;
  layers: number;
  data: number[];
  tileset: { image?: string | null; autotiles?: (string | null)[]; priorities?: number[]; images?: (string | null)[]; flags?: number[] };
  panorama: string | null;
  shiftY?: number;
  /** XP y MV con bucle: "half" (mosaico a media velocidad); MV "!": "map" (1:1); MV sin bucle: "fixed" (una vez, en el origen) */
  panoMode?: "half" | "map" | "fixed";
  start: [number, number] | null;
  player?: { char: string | null; single: boolean; index: number };
  events: RMEvent[];
};

const maps = new Map<string, Promise<RMMap | null>>();
const images = new Map<string, Promise<HTMLImageElement | null>>();

export function loadMap(aid: string, id: number): Promise<RMMap | null> {
  const key = `${aid}/${id}`;
  if (!maps.has(key)) {
    maps.set(
      key,
      fetch(`/api/analyses/${aid}/rmmap/${id}`)
        .then((r) => (r.ok ? (r.json() as Promise<RMMap>) : null))
        .catch(() => null),
    );
  }
  return maps.get(key)!;
}

function loadImage(url: string): Promise<HTMLImageElement | null> {
  if (!images.has(url)) {
    images.set(
      url,
      new Promise((res) => {
        const img = new Image();
        img.onload = () => res(img);
        img.onerror = () => res(null);
        img.src = url;
      }),
    );
  }
  return images.get(url)!;
}

/** Página activa: la última cuya condición se cumple (si no se puede calcular, no cuenta). */
export function activePage(ev: RMEvent, env: Env): RMPage | null {
  for (let i = ev.pages.length - 1; i >= 0; i--) {
    const pg = ev.pages[i];
    if (!pg.cond) return pg;
    try {
      if (evalBool(pg.cond, env)) return pg;
    } catch {
      /* desconocida: se toma como que no */
    }
  }
  return null;
}

// --- autotiles de XP: 48 formas, cada una con 4 cuartos de 16 px (numerados 1..48 en la imagen de 96×128)
const XP_AUTOTILES = [
  [27, 28, 33, 34], [5, 28, 33, 34], [27, 6, 33, 34], [5, 6, 33, 34], [27, 28, 33, 12], [5, 28, 33, 12], [27, 6, 33, 12], [5, 6, 33, 12],
  [27, 28, 11, 34], [5, 28, 11, 34], [27, 6, 11, 34], [5, 6, 11, 34], [27, 28, 11, 12], [5, 28, 11, 12], [27, 6, 11, 12], [5, 6, 11, 12],
  [25, 26, 31, 32], [25, 6, 31, 32], [25, 26, 31, 12], [25, 6, 31, 12], [15, 16, 21, 22], [15, 16, 21, 12], [15, 16, 11, 22], [15, 16, 11, 12],
  [29, 30, 35, 36], [29, 30, 11, 36], [5, 30, 35, 36], [5, 30, 11, 36], [39, 40, 45, 46], [5, 40, 45, 46], [39, 6, 45, 46], [5, 6, 45, 46],
  [25, 30, 31, 36], [15, 16, 45, 46], [13, 14, 19, 20], [13, 14, 19, 12], [17, 18, 23, 24], [17, 18, 11, 24], [41, 42, 47, 48], [5, 42, 47, 48],
  [37, 38, 43, 44], [37, 6, 43, 44], [13, 18, 19, 24], [13, 14, 43, 44], [37, 42, 43, 48], [17, 18, 47, 48], [13, 18, 43, 48], [1, 2, 7, 8],
];

// --- autotiles de MV/MZ (rpg_core.js): [x, y] de cada cuarto en medios tiles
type Q = [number, number][];
const FLOOR: Q[] = [
  [[2, 4], [1, 4], [2, 3], [1, 3]], [[2, 0], [1, 4], [2, 3], [1, 3]], [[2, 4], [3, 0], [2, 3], [1, 3]], [[2, 0], [3, 0], [2, 3], [1, 3]],
  [[2, 4], [1, 4], [2, 3], [3, 1]], [[2, 0], [1, 4], [2, 3], [3, 1]], [[2, 4], [3, 0], [2, 3], [3, 1]], [[2, 0], [3, 0], [2, 3], [3, 1]],
  [[2, 4], [1, 4], [2, 1], [1, 3]], [[2, 0], [1, 4], [2, 1], [1, 3]], [[2, 4], [3, 0], [2, 1], [1, 3]], [[2, 0], [3, 0], [2, 1], [1, 3]],
  [[2, 4], [1, 4], [2, 1], [3, 1]], [[2, 0], [1, 4], [2, 1], [3, 1]], [[2, 4], [3, 0], [2, 1], [3, 1]], [[2, 0], [3, 0], [2, 1], [3, 1]],
  [[0, 4], [1, 4], [0, 3], [1, 3]], [[0, 4], [3, 0], [0, 3], [1, 3]], [[0, 4], [1, 4], [0, 3], [3, 1]], [[0, 4], [3, 0], [0, 3], [3, 1]],
  [[2, 2], [1, 2], [2, 3], [1, 3]], [[2, 2], [1, 2], [2, 3], [3, 1]], [[2, 2], [1, 2], [2, 1], [1, 3]], [[2, 2], [1, 2], [2, 1], [3, 1]],
  [[2, 4], [3, 4], [2, 3], [3, 3]], [[2, 4], [3, 4], [2, 1], [3, 3]], [[2, 0], [3, 4], [2, 3], [3, 3]], [[2, 0], [3, 4], [2, 1], [3, 3]],
  [[2, 4], [1, 4], [2, 5], [1, 5]], [[2, 0], [1, 4], [2, 5], [1, 5]], [[2, 4], [3, 0], [2, 5], [1, 5]], [[2, 0], [3, 0], [2, 5], [1, 5]],
  [[0, 4], [3, 4], [0, 3], [3, 3]], [[2, 2], [1, 2], [2, 5], [1, 5]], [[0, 2], [1, 2], [0, 3], [1, 3]], [[0, 2], [1, 2], [0, 3], [3, 1]],
  [[2, 2], [3, 2], [2, 3], [3, 3]], [[2, 2], [3, 2], [2, 1], [3, 3]], [[2, 4], [3, 4], [2, 5], [3, 5]], [[2, 0], [3, 4], [2, 5], [3, 5]],
  [[0, 4], [1, 4], [0, 5], [1, 5]], [[0, 4], [3, 0], [0, 5], [1, 5]], [[0, 2], [3, 2], [0, 3], [3, 3]], [[0, 2], [1, 2], [0, 5], [1, 5]],
  [[0, 4], [3, 4], [0, 5], [3, 5]], [[2, 2], [3, 2], [2, 5], [3, 5]], [[0, 2], [3, 2], [0, 5], [3, 5]], [[0, 0], [1, 0], [0, 1], [1, 1]],
];
const WALL: Q[] = [
  [[2, 2], [1, 2], [2, 1], [1, 1]], [[0, 2], [1, 2], [0, 1], [1, 1]], [[2, 0], [1, 0], [2, 1], [1, 1]], [[0, 0], [1, 0], [0, 1], [1, 1]],
  [[2, 2], [3, 2], [2, 1], [3, 1]], [[0, 2], [3, 2], [0, 1], [3, 1]], [[2, 0], [3, 0], [2, 1], [3, 1]], [[0, 0], [3, 0], [0, 1], [3, 1]],
  [[2, 2], [1, 2], [2, 3], [1, 3]], [[0, 2], [1, 2], [0, 3], [1, 3]], [[2, 0], [1, 0], [2, 3], [1, 3]], [[0, 0], [1, 0], [0, 3], [1, 3]],
  [[2, 2], [3, 2], [2, 3], [3, 3]], [[0, 2], [3, 2], [0, 3], [3, 3]], [[2, 0], [3, 0], [2, 3], [3, 3]], [[0, 0], [3, 0], [0, 3], [3, 3]],
];
const WATERFALL: Q[] = [
  [[2, 0], [1, 0], [2, 1], [1, 1]], [[0, 0], [1, 0], [0, 1], [1, 1]], [[2, 0], [3, 0], [2, 1], [3, 1]], [[0, 0], [3, 0], [0, 1], [3, 1]],
];

export type Imgs = { tileset: HTMLImageElement | null; autotiles: (HTMLImageElement | null)[]; sets: (HTMLImageElement | null)[]; pano: HTMLImageElement | null; chars: Map<string, HTMLImageElement | null> };

function drawTileXP(c: CanvasRenderingContext2D, im: Imgs, id: number, dx: number, dy: number) {
  if (id >= 384) {
    if (!im.tileset) return;
    const t = id - 384;
    c.drawImage(im.tileset, (t % 8) * 32, Math.floor(t / 8) * 32, 32, 32, dx, dy, 32, 32);
  } else if (id >= 48) {
    const img = im.autotiles[Math.floor(id / 48) - 1];
    if (!img) return;
    if (img.height <= 32) {
      c.drawImage(img, 0, 0, 32, 32, dx, dy, 32, 32);
      return;
    }
    const q = XP_AUTOTILES[id % 48];
    for (let i = 0; i < 4; i++) {
      const n = q[i] - 1;
      c.drawImage(img, (n % 6) * 16, Math.floor(n / 6) * 16, 16, 16, dx + (i % 2) * 16, dy + Math.floor(i / 2) * 16, 16, 16);
    }
  }
}

function drawTileMV(c: CanvasRenderingContext2D, im: Imgs, id: number, dx: number, dy: number, T: number) {
  if (id <= 0) return;
  if (id < 1024) {
    const img = im.sets[5 + Math.floor(id / 256)];
    if (!img) return;
    const sx = ((Math.floor(id / 128) % 2) * 8 + (id % 8)) * T;
    const sy = (Math.floor((id % 256) / 8) % 16) * T;
    c.drawImage(img, sx, sy, T, T, dx, dy, T, T);
    return;
  }
  if (id >= 1536 && id < 1664) {
    const img = im.sets[4];
    if (!img) return;
    const t = id - 1536;
    c.drawImage(img, (t % 8) * T, Math.floor(t / 8) * T, T, T, dx, dy, T, T);
    return;
  }
  if (id < 2048 || id >= 8192) return;
  const kind = Math.floor((id - 2048) / 48);
  const shape = (id - 2048) % 48;
  const tx = kind % 8;
  const ty = Math.floor(kind / 8);
  let bx = 0;
  let by = 0;
  let set = 0;
  let table: Q[] = FLOOR;
  if (id < 2816) {
    set = 0;
    if (kind === 0) [bx, by] = [0, 0];
    else if (kind === 1) [bx, by] = [0, 3];
    else if (kind === 2) [bx, by] = [6, 0];
    else if (kind === 3) [bx, by] = [6, 3];
    else {
      bx = Math.floor(tx / 4) * 8;
      by = ty * 6 + (Math.floor(tx / 2) % 2) * 3;
      if (kind % 2 === 1) {
        bx += 6;
        table = WATERFALL;
      }
    }
  } else if (id < 4352) {
    set = 1;
    bx = tx * 2;
    by = (ty - 2) * 3;
  } else if (id < 5888) {
    set = 2;
    bx = tx * 2;
    by = (ty - 6) * 2;
    table = WALL;
  } else {
    set = 3;
    bx = tx * 2;
    by = Math.floor((ty - 10) * 2.5 + (ty % 2 === 1 ? 0.5 : 0));
    if (ty % 2 === 1) table = WALL;
  }
  const img = im.sets[set];
  const q = table[shape];
  if (!img || !q) return;
  const h = T / 2;
  for (let i = 0; i < 4; i++) {
    c.drawImage(img, (bx * 2 + q[i][0]) * h, (by * 2 + q[i][1]) * h, h, h, dx + (i % 2) * h, dy + Math.floor(i / 2) * h, h, h);
  }
}

type Sprite = { x: number; y: number; char: string | null; single: boolean; obj: boolean; index: number; dir: number; pattern: number; tile: number; opacity: number; blend?: number; priority: number; focus: boolean };

function drawSprite(c: CanvasRenderingContext2D, m: RMMap, im: Imgs, s: Sprite, camX: number, camY: number) {
  const T = m.tile;
  const px = s.x * T - camX;
  const py = s.y * T - camY;
  if (s.focus) {
    c.save();
    c.strokeStyle = "rgba(255, 214, 90, 0.95)";
    c.fillStyle = "rgba(255, 214, 90, 0.18)";
    c.lineWidth = 2;
    c.beginPath();
    c.ellipse(px + T / 2, py + T - 4, T * 0.45, T * 0.2, 0, 0, Math.PI * 2);
    c.fill();
    c.stroke();
    c.restore();
  }
  c.save();
  c.globalAlpha = Math.max(0, Math.min(1, s.opacity / 255));
  // mezcla: 1 = suma (luces), 2 = resta
  if (s.blend === 1) c.globalCompositeOperation = "lighter";
  else if (s.blend === 2) c.globalCompositeOperation = "difference";
  if (s.char) {
    const img = im.chars.get(s.char);
    if (img) {
      let fw: number, fh: number, sx: number, sy: number;
      const row = Math.max(0, Math.floor(s.dir / 2) - 1);
      if (m.engine === "XP") {
        fw = img.width / 4;
        fh = img.height / 4;
        sx = (s.pattern % 4) * fw;
        sy = row * fh;
      } else if (s.single) {
        fw = img.width / 3;
        fh = img.height / 4;
        sx = (s.pattern % 3) * fw;
        sy = row * fh;
      } else {
        fw = img.width / 12;
        fh = img.height / 8;
        sx = (((s.index % 4) * 3) + (s.pattern % 3)) * fw;
        sy = (Math.floor(s.index / 4) * 4 + row) * fh;
      }
      const shift = s.obj ? 0 : m.shiftY ?? (m.engine === "MV" ? 6 : 0);
      c.drawImage(img, sx, sy, fw, fh, Math.round(px + T / 2 - fw / 2), Math.round(py + T - fh - shift), fw, fh);
    }
  } else if (s.tile > 0) {
    if (m.engine === "XP") drawTileXP(c, im, s.tile, px, py);
    else drawTileMV(c, im, s.tile, px, py, T);
  }
  c.restore();
}

export async function loadMapImages(m: RMMap, assetUrl: (p: string) => string | null): Promise<Imgs> {
  const load = (p: string | null | undefined) => {
    const u = p ? assetUrl(p) : null;
    return u ? loadImage(u) : Promise.resolve(null);
  };
  const charNames = new Set<string>();
  m.events.forEach((e) => e.pages.forEach((p) => p.char && charNames.add(p.char)));
  if (m.player?.char) charNames.add(m.player.char);
  const chars = new Map<string, HTMLImageElement | null>();
  const [tileset, autotiles, sets, pano] = await Promise.all([
    load(m.tileset.image),
    Promise.all((m.tileset.autotiles ?? []).map((x) => load(x))),
    Promise.all((m.tileset.images ?? []).map((x) => load(x))),
    load(m.panorama),
    ...[...charNames].map(async (n) => chars.set(n, await load(n))),
  ]);
  return { tileset, autotiles, sets, pano, chars } as Imgs;
}

/**
 * Dibuja el mapa en `c` (W×H). Sin `cam`, centra la vista en el evento `focus` (o en el inicio / el centro).
 * Con `cam` = {x: 0, y: 0} y W×H del tamaño del mapa, dibuja el mapa entero.
 */
export function drawMap(c: CanvasRenderingContext2D, map: RMMap, im: Imgs, env: Env, focus: number | null, W: number, H: number, cam?: { x: number; y: number }) {
  c.imageSmoothingEnabled = false;
  c.fillStyle = "#000";
  c.fillRect(0, 0, W, H);
  const T = map.tile;
  const mw = map.width * T;
  const mh = map.height * T;

  // sprites: eventos con su página activa y el jugador en el punto de inicio
  const sprites: Sprite[] = [];
  let fx: number | null = null;
  let fy: number | null = null;
  for (const ev of map.events) {
    const pg = activePage(ev, env);
    if (ev.id === focus) [fx, fy] = [ev.x, ev.y];
    if (!pg || (!pg.char && pg.tile <= 0)) continue;
    sprites.push({ ...pg, x: ev.x, y: ev.y, focus: ev.id === focus });
  }
  if (map.start && map.player?.char) {
    sprites.push({ ...map.player, obj: false, x: map.start[0], y: map.start[1], dir: 2, pattern: map.engine === "XP" ? 0 : 1, tile: 0, opacity: 255, priority: 1, focus: false });
    if (fx === null) [fx, fy] = map.start;
  }
  let camX: number, camY: number;
  if (cam) [camX, camY] = [cam.x, cam.y];
  else {
    const cx = fx === null ? mw / 2 : fx * T + T / 2;
    const cy = fy === null ? mh / 2 : fy! * T + T / 2;
    camX = mw <= W ? (mw - W) / 2 : Math.max(0, Math.min(mw - W, cx - W / 2));
    camY = mh <= H ? (mh - H) / 2 : Math.max(0, Math.min(mh - H, cy - H / 2));
  }

  const panoMode = map.panoMode ?? "half";
  if (im.pano && panoMode === "fixed") {
    c.drawImage(im.pano, Math.round(-camX), Math.round(-camY));
  } else if (im.pano) {
    const pat = c.createPattern(im.pano, "repeat");
    const k = panoMode === "map" ? 1 : 2;
    if (pat) {
      c.save();
      c.translate(-camX / k, -camY / k);
      c.fillStyle = pat;
      c.fillRect(camX / k, camY / k, W, H);
      c.restore();
    }
  }

  const x0 = Math.max(0, Math.floor(camX / T));
  const y0 = Math.max(0, Math.floor(camY / T));
  const x1 = Math.min(map.width - 1, Math.floor((camX + W) / T));
  const y1 = Math.min(map.height - 1, Math.floor((camY + H) / T));
  const pri = map.tileset.priorities ?? [];
  const flags = map.tileset.flags ?? [];
  const above = (id: number) => (map.engine === "XP" ? (pri[id] ?? 0) > 0 : ((flags[id] ?? 0) & 0x10) !== 0);
  const tiles = (high: boolean) => {
    for (let z = 0; z < map.layers; z++) {
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) {
          const id = map.data[(z * map.height + y) * map.width + x] ?? 0;
          if (id <= 0 || above(id) !== high) continue;
          const dx = x * T - camX;
          const dy = y * T - camY;
          if (map.engine === "XP") drawTileXP(c, im, id, dx, dy);
          else drawTileMV(c, im, id, dx, dy, T);
        }
      }
    }
  };
  tiles(false);
  // debajo (0), al nivel (1) y encima (2) de los personajes; dentro de cada nivel, de arriba hacia abajo
  sprites.sort((a, b) => a.priority - b.priority || a.y - b.y);
  for (const s of sprites) drawSprite(c, map, im, s, camX, camY);
  tiles(true);
}

/** El mapa entero como imagen chica (data URL), de `max` px de lado como mucho. */
export async function mapThumbnail(aid: string, id: number, assetUrl: (p: string) => string | null, env: Env, max = 360): Promise<{ url: string; w: number; h: number; map: RMMap } | null> {
  const m = await loadMap(aid, id);
  if (!m || !m.width || !m.height) return null;
  const im = await loadMapImages(m, assetUrl);
  const mw = m.width * m.tile;
  const mh = m.height * m.tile;
  const full = document.createElement("canvas");
  const k0 = Math.min(1, (max * 2.5) / Math.max(mw, mh)); // se dibuja ya achicado (más rápido)
  full.width = Math.ceil(mw * k0);
  full.height = Math.ceil(mh * k0);
  const fc = full.getContext("2d")!;
  fc.scale(k0, k0);
  drawMap(fc, m, im, env, null, mw, mh, { x: 0, y: 0 });
  const k = Math.min(1, max / Math.max(full.width, full.height));
  const out = document.createElement("canvas");
  out.width = Math.max(1, Math.round(full.width * k));
  out.height = Math.max(1, Math.round(full.height * k));
  const oc = out.getContext("2d")!;
  oc.imageSmoothingQuality = "high";
  oc.drawImage(full, 0, 0, out.width, out.height);
  return { url: out.toDataURL("image/png"), w: out.width, h: out.height, map: m };
}

export function RMMapView({
  aid,
  mapId,
  focus,
  env,
  W,
  H,
  assetUrl,
}: {
  aid: string;
  mapId: number;
  focus: number | null;
  env: Env;
  W: number;
  H: number;
  assetUrl: (p: string) => string | null;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [map, setMap] = useState<RMMap | null>(null);
  const [im, setIm] = useState<Imgs | null>(null);

  useEffect(() => {
    let alive = true;
    setMap(null);
    setIm(null);
    loadMap(aid, mapId).then(async (m) => {
      if (!alive || !m) return;
      const imgs = await loadMapImages(m, assetUrl);
      if (!alive) return;
      setMap(m);
      setIm(imgs);
    });
    return () => {
      alive = false;
    };
  }, [aid, mapId, assetUrl]);

  useEffect(() => {
    const cv = ref.current;
    if (!cv || !map || !im) return;
    drawMap(cv.getContext("2d")!, map, im, env, focus, W, H);
  }, [map, im, env, focus, W, H]);

  return <canvas ref={ref} width={W} height={H} className="rm-map" style={{ position: "absolute", left: 0, top: 0, imageRendering: "pixelated" }} />;
}
