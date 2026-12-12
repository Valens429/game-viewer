import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactElement } from "react";
import { evalBool, type Env } from "./pyeval";
import { useAnalysis } from "./store";
import type { SpriteNode } from "./types";

/** Dibuja una imagen armada por el juego (composites, switches, layeredimage) usando los valores de `env`. */

/** Atributos elegidos para un layeredimage: grupo → atributo. */
export type Picks = Record<string, string>;

type Ctx = {
  defs: Record<string, { node: SpriteNode }>;
  env: Env;
  picks: Picks;
  url: (path: string) => string | null;
  byName: (name: string) => string | null;
};

const MAX_DEPTH = 12;

const KW = new Set(["True", "False", "None", "and", "or", "not", "in", "is", "if", "else"]);
/** Copia del entorno con las variables que nombra `cond` y no tienen valor puestas en falso. */
function withMissingFalse(cond: string, env: Env): Env {
  const out: Env = { ...env };
  for (const m of cond.replace(/(["'])(?:\\.|(?!\1).)*\1/g, "").matchAll(/[A-Za-z_][A-Za-z0-9_]*/g)) {
    const name = m[0];
    if (!KW.has(name) && !(name in out)) out[name] = false;
  }
  return out;
}

function resolve(n: SpriteNode, c: Ctx, depth = 0): SpriteNode | null {
  if (depth > MAX_DEPTH) return null;
  if (n.k === "switch") {
    for (const cs of n.cases) {
      let ok = false;
      try {
        ok = evalBool(cs.cond, c.env);
      } catch {
        // Variable sin valor (se empezó a mitad del juego): las banderas de los sprites ("mshadow == False",
        // "blush") arrancan en falso, así que se reintenta con las que faltan como falsas.
        try {
          ok = evalBool(cs.cond, withMissingFalse(cs.cond, c.env));
        } catch {
          ok = false;
        }
      }
      if (ok) return resolve(cs.n, c, depth + 1);
    }
    return null;
  }
  if (n.k === "ref") {
    const d = c.defs[n.name];
    if (d) return resolve(d.node, c, depth + 1);
    return n;
  }
  return n;
}

/** Tamaño de una imagen: el del composite, o null si no se conoce. */
export function spriteSize(n: SpriteNode, defs: Ctx["defs"], depth = 0): [number, number] | null {
  if (depth > MAX_DEPTH) return null;
  if (n.k === "comp") return n.size;
  if (n.k === "xform") {
    if (n.size) return n.size;
    const inner = spriteSize(n.n, defs, depth + 1);
    if (!inner) return null;
    return [inner[0] * Math.abs(n.xzoom ?? n.zoom ?? 1), inner[1] * Math.abs(n.yzoom ?? n.zoom ?? 1)];
  }
  if (n.k === "ref") return defs[n.name] ? spriteSize(defs[n.name].node, defs, depth + 1) : null;
  if (n.k === "switch") {
    for (const c of n.cases) {
      const s = spriteSize(c.n, defs, depth + 1);
      if (s) return s;
    }
  }
  return null;
}

function render(
  n: SpriteNode,
  x: number,
  y: number,
  c: Ctx,
  key: string,
  depth = 0,
  box?: [number, number],
): ReactElement | null {
  const r = resolve(n, c, depth);
  if (!r || r.k === "null" || r.k === "unknown") return null;
  const pos: CSSProperties = { position: "absolute", left: x, top: y, ...(box ? { width: box[0], height: box[1] } : {}) };
  if (r.k === "color") return <div key={key} style={{ ...pos, ...(box ? {} : { width: "100%", height: "100%" }), background: r.color }} />;
  if (r.k === "text") return r.text ? <div key={key} style={{ ...pos, color: "#fff", whiteSpace: "pre" }}>{r.text}</div> : null;
  if (r.k === "file") {
    const u = c.url(r.path);
    return u ? <img key={key} src={u} alt="" draggable={false} style={pos} onError={(e) => { e.currentTarget.style.display = "none"; }} /> : null;
  }
  if (r.k === "ref") {
    // imagen suelta por nombre ("eileen happy" → archivo)
    const f = c.byName(r.name);
    const u = f ? c.url(f) : null;
    return u ? <img key={key} src={u} alt={r.name} draggable={false} style={pos} onError={(e) => { e.currentTarget.style.display = "none"; }} /> : null;
  }
  if (r.k === "xform") {
    const xz = r.xzoom ?? r.zoom ?? 1;
    const yz = r.yzoom ?? r.zoom ?? 1;
    const inner = spriteSize(r.n, c.defs);
    if (r.size && !inner) return render(r.n, x, y, c, key + "s", depth + 1, r.size); // archivo suelto a un tamaño fijo
    let sx = xz, sy = yz;
    if (r.size && inner) {
      sx = r.size[0] / inner[0];
      sy = r.size[1] / inner[1];
    }
    const flipOnly = Math.abs(xz) === 1 && yz === 1 && !r.size;
    return (
      <div
        key={key}
        style={{ position: "absolute", left: x, top: y, transformOrigin: flipOnly ? "50% 50%" : "0 0", transform: `scale(${sx}, ${sy})` }}
      >
        {render(r.n, 0, 0, c, key + "x", depth + 1)}
      </div>
    );
  }
  if (r.k === "comp") {
    const sz = r.size;
    return (
      <div key={key} style={{ ...pos, width: sz?.[0] ?? 0, height: sz?.[1] ?? 0 }}>
        {r.layers.map((ly, i) => render(ly.n, ly.pos[0], ly.pos[1], c, `${key}.${i}`, depth + 1))}
      </div>
    );
  }
  if (r.k === "layered") {
    const kids: (ReactElement | null)[] = [];
    r.always.forEach((a, i) => kids.push(render(a, 0, 0, c, `${key}a${i}`, depth + 1)));
    r.groups.forEach((g, gi) => {
      const want = c.picks[g.name];
      const at = g.attrs.find((a) => a.name === want) ?? (want === undefined ? g.attrs.find((a) => a.default) : undefined);
      if (at) kids.push(render(at.n, 0, 0, c, `${key}g${gi}`, depth + 1));
    });
    return (
      <div key={key} style={{ ...pos, width: 0, height: 0 }}>
        {kids}
      </div>
    );
  }
  return null;
}

const lowerCache = new WeakMap<object, Map<string, string>>();
/**
 * Ruta real de un archivo de imagen, sin importar mayúsculas (Windows y Ren'Py no las distinguen).
 * Ren'Py resuelve "../images/x.png", "./x.png" o "/x.png" contra game/ (y busca también en images/);
 * si nada coincide se prueba por el final de la ruta, siempre que no sea ambiguo.
 */
export function realPath(files: string[], p: string): string {
  let m = lowerCache.get(files);
  if (!m) {
    m = new Map();
    const dup = new Set<string>();
    for (const f of files) {
      const lf = f.toLowerCase();
      m.set(lf, f);
      if (lf.includes("/game/")) m.set(lf.split("/game/")[1], f); // relativa a game/
    }
    const suf = new Map<string, string>();
    for (const f of files) {
      const parts = f.toLowerCase().split("/");
      for (let i = 1; i < parts.length; i++) {
        const k = parts.slice(i).join("/");
        if (suf.has(k) && suf.get(k) !== f) dup.add(k);
        else suf.set(k, f);
      }
    }
    for (const [k, f] of suf) if (!dup.has(k) && !m.has(k)) m.set(k, f);
    lowerCache.set(files, m);
  }
  let k = p.toLowerCase().replace(/\\/g, "/");
  while (/^(\.\.\/|\.\/|\/)/.test(k)) k = k.replace(/^(\.\.\/|\.\/|\/)/, "");
  return m.get(k) ?? m.get("images/" + k) ?? p;
}

/** Imagen armada con su tamaño real, escalada para entrar en el alto `height` (px o %). */
export function SpriteView({
  name,
  env,
  picks = {},
  height,
  scale: fixedScale,
  className,
}: {
  name: string;
  env: Env;
  picks?: Picks;
  height?: number | string;
  /** Escala fija (1 = tamaño real): en lugar de ajustarse a un alto. */
  scale?: number;
  className?: string;
}) {
  const { data, assetUrl, imageFile } = useAnalysis();
  const sp = data.assets.sprites;
  const outer = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const def = sp?.defs[name];
  const size = def && sp ? spriteSize(def.node, sp.defs) : null;
  const w = size?.[0] ?? 500;
  const h = size?.[1] ?? 700;

  useLayoutEffect(() => {
    const el = outer.current;
    if (!el) return;
    if (fixedScale !== undefined) {
      setScale(fixedScale);
      return;
    }
    if (typeof height === "number") {
      setScale(height / h);
      return;
    }
    if (height === undefined) return;
    // alto en %: se mide el contenedor
    const parent = el.parentElement;
    if (!parent) return;
    const pct = parseFloat(height) / 100 || 1;
    const fit = () => setScale((parent.clientHeight * pct) / h || 0.0001);
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(parent);
    return () => ro.disconnect();
  }, [h, height, fixedScale]);

  if (!def || !sp) return null;
  const ctx: Ctx = {
    defs: sp.defs,
    env,
    picks,
    url: (p) => {
      return assetUrl(realPath(data.assets.files.image, p));
    },
    byName: (n) => {
      const f = imageFile(n);
      return f ? realPath(data.assets.files.image, f) : null;
    },
  };
  return (
    <div ref={outer} className={className} style={{ width: w * scale, height: h * scale, position: "relative", flexShrink: 0 }}>
      <div style={{ position: "absolute", left: 0, top: 0, width: w, height: h, transform: `scale(${scale})`, transformOrigin: "0 0" }}>
        {render({ k: "ref", name }, 0, 0, ctx, "r")}
      </div>
    </div>
  );
}

/** ¿Es `image` (p. ej. "angel neutraldoll") una imagen armada por el juego? */
export function spriteName(image: string, defs: Record<string, unknown> | undefined): string | null {
  if (!defs) return null;
  const n = image.trim().split(/\s+/).join(" ");
  if (n in defs) return n;
  // `show angel neutraldoll with dissolve` ya viene sin el `with`; probar quitando atributos del final
  const parts = n.split(" ");
  while (parts.length > 1) {
    parts.pop();
    const cand = parts.join(" ");
    if (cand in defs) return cand;
  }
  // `show ghost` cuando solo existe `ghost 1`: Ren'Py elige la imagen de esa etiqueta
  const pre = Object.keys(defs).filter((k) => k.startsWith(n + " ")).sort();
  return pre[0] ?? null;
}

// ---- colocación en pantalla (at / transform) --------------------------------------------------

type Props = Record<string, string>;

/** Transforms que trae Ren'Py. */
export const BUILTIN_AT: Record<string, Props> = {
  left: { xalign: "0.0", yalign: "1.0" },
  right: { xalign: "1.0", yalign: "1.0" },
  center: { xalign: "0.5", yalign: "1.0" },
  truecenter: { xalign: "0.5", yalign: "0.5" },
  topleft: { xalign: "0.0", yalign: "0.0" },
  topright: { xalign: "1.0", yalign: "0.0" },
  top: { xalign: "0.5", yalign: "0.0" },
  offscreenleft: { xpos: "-1.0", xanchor: "1.0", yalign: "1.0" },
  offscreenright: { xpos: "1.0", xanchor: "0.0", yalign: "1.0" },
};
/** Nombres de posición habituales en juegos que muestran personajes con su propia función (`apos = "left"`). */
const LEGACY_X: Record<string, string> = {
  farleft: "0.1", left: "0.27", midleft: "0.36", mid: "0.5", middle: "0.5", center: "0.5", midright: "0.64",
  right: "0.73", farright: "0.84",
};

/** Junta las propiedades de una lista de transforms (`"left, zoomed"`); `pos:x` usa la tabla de posiciones habituales. */
export function mergeAt(
  at: string | null | undefined,
  transforms: Record<string, Props> | undefined,
  alias?: Record<string, string>,
): Props {
  const out: Props = {};
  if (!at) return out;
  for (const raw of at.split(",")) {
    const tok = raw.trim().split("(")[0].trim();
    if (!tok) continue;
    if (tok.startsWith("pos:")) {
      const name = tok.slice(4);
      const t = alias?.[name] ?? (transforms?.[name + "pos"] ? name + "pos" : undefined);
      if (t && transforms?.[t]) { Object.assign(out, transforms[t]); continue; }
      const x = LEGACY_X[name];
      if (x) Object.assign(out, { xalign: x, yalign: "1.0" });
      continue;
    }
    Object.assign(out, transforms?.[tok] ?? BUILTIN_AT[tok] ?? {});
  }
  return out;
}

const toPx = (v: string, total: number) => (v.includes(".") ? parseFloat(v) * total : parseFloat(v));
const toAnchor = (v: string) => (v.includes(".") ? `${-parseFloat(v) * 100}%` : `${-parseFloat(v)}px`);

/** Una imagen puesta en el escenario con su `at`, en coordenadas del juego (W×H). Por defecto: abajo al centro. */
export function Placed({ image, at, env, W, H }: { image: string; at?: string | null; env: Env; W: number; H: number }) {
  const { data, assetUrl, imageFile } = useAnalysis();
  const sp = data.assets.sprites;
  // imágenes que trae Ren'Py sin archivo
  if (image === "black" || image === "white")
    return <div style={{ position: "absolute", inset: 0, background: image === "black" ? "#000" : "#fff" }} />;
  // `show console_text "hola"`: el texto entre comillas es un parámetro, no parte del nombre
  const param = /\s+(["'])(.*)\1\s*$/.exec(image);
  if (param) image = image.slice(0, param.index);
  // `show "gui/x.png"` / `scene Image("bg.png")`: una ruta de archivo en vez de un nombre de imagen
  const lit = /^(?:Image\s*\(\s*)?(["'])(.+?\.(?:png|jpe?g|webp|avif|gif|bmp))\1/i.exec(image);
  if (lit) {
    const u = assetUrl(realPath(data.assets.files.image, lit[2]));
    if (u) {
      const pl = mergeAt(at, sp?.transforms, sp?.pos_alias);
      return (
        <div style={{ position: "absolute", left: pl.xpos ? toPx(pl.xpos, W) : 0, top: pl.ypos ? toPx(pl.ypos, H) : 0 }}>
          <img src={u} alt={lit[2]} draggable={false} style={{ display: "block" }} />
        </div>
      );
    }
  }
  const sn = spriteName(image, sp?.defs);
  const top: SpriteNode | null = sn ? sp!.defs[sn].node : exprNode(image);
  if (top?.k === "color" && !top.size) return <div style={{ position: "absolute", inset: 0, background: top.color }} />;
  // la posición que trae la propia imagen (`image x:` con `xpos …`) va primero; el `at` la pisa
  const p = { ...(sn ? placeOf(sp!.defs[sn].node, sp!.defs) : {}), ...mergeAt(at, sp?.transforms, sp?.pos_alias) };
  let xpos = "0.5", ypos = "1.0", xanchor = "0.5", yanchor = "1.0";
  const frac = (v: string) => (v.includes(".") ? v : `${v}.0`); // align siempre es fracción
  if (p.xalign) xpos = xanchor = frac(p.xalign);
  if (p.yalign) ypos = yanchor = frac(p.yalign);
  if (p.align) { const [a, b] = p.align.replace(/[()]/g, "").split(","); if (b) { xpos = xanchor = frac(a.trim()); ypos = yanchor = frac(b.trim()); } }
  if (p.xcenter) { xpos = p.xcenter; xanchor = "0.5"; }
  if (p.ycenter) { ypos = p.ycenter; yanchor = "0.5"; }
  if (p.xpos) xpos = p.xpos;
  if (p.ypos) ypos = p.ypos;
  if (p.xanchor) xanchor = p.xanchor;
  if (p.yanchor) yanchor = p.yanchor;
  const z = parseFloat(p.zoom ?? "1") || 1;
  const xz = parseFloat(p.xzoom ?? "1") || 1;
  const yz = parseFloat(p.yzoom ?? "1") || 1;
  const box: CSSProperties = {
    position: "absolute",
    left: toPx(xpos, W),
    top: toPx(ypos, H),
    transform: `translate(${toAnchor(xanchor)}, ${toAnchor(yanchor)})`,
  };
  const flip: CSSProperties = xz < 0 ? { transform: "scaleX(-1)" } : {};
  if (top?.k === "color" && top.size) return <div style={{ ...box, width: top.size[0], height: top.size[1], background: top.color }} />;
  if (top?.k === "text") {
    const t = param?.[2] ?? top.text;
    return t ? <div style={{ ...box, color: "#fff", fontSize: 28, whiteSpace: "pre" }}>{t}</div> : null;
  }
  const flat = sn ? flatFile(sp!.defs[sn].node, sp!.defs, imageFile) : null;
  if (flat) {
    const u = assetUrl(realPath(data.assets.files.image, flat.path)) ?? undefined;
    const zz = z * Math.abs(xz) * flat.zoom;
    // color liso (`ColorizeMatrix(c, c)`): la imagen hace de máscara de un rectángulo de ese color
    const solid: CSSProperties | null = flat.solid && u
      ? { position: "absolute", inset: 0, background: flat.solid, maskImage: `url("${u}")`, maskSize: "100% 100%",
          WebkitMaskImage: `url("${u}")`, WebkitMaskSize: "100% 100%" }
      : null;
    return (
      <div style={box}>
        <div style={{ position: "relative", zoom: zz, ...flip }}>
          <img src={u} alt={image} draggable={false} style={{ display: "block", ...(solid ? { opacity: 0 } : {}) }} />
          {solid && <div style={solid} />}
        </div>
      </div>
    );
  }
  if (sn) {
    return (
      <div style={box}>
        <div style={flip}>
          <SpriteView name={sn} env={env} scale={z * Math.abs(xz) * (yz === 1 ? 1 : Math.abs(yz))} />
        </div>
      </div>
    );
  }
  const tag = image.split(/\s+/)[0];
  const f = imageFile(image) ?? imageFile(tag) ?? byTag(data.assets.image_map, image);
  const url = f ? assetUrl(realPath(data.assets.files.image, f)) : null;
  if (!url) return <div style={box} className="stage-chip">{image}</div>;
  return (
    <div style={box}>
      <img src={url} alt={image} draggable={false} style={{ display: "block", zoom: z * Math.abs(xz), ...flip }} />
    </div>
  );
}

/** Si una imagen armada es en realidad un solo archivo con zoom (`Transform("x.png", zoom=.5)`), lo devuelve. */
function flatFile(
  n: SpriteNode,
  defs: Record<string, { node: SpriteNode }>,
  file: (name: string) => string | null,
  depth = 0,
): { path: string; zoom: number; solid?: string } | null {
  if (depth > 8) return null;
  if (n.k === "file") return { path: n.path, zoom: 1 };
  if (n.k === "ref") {
    if (defs[n.name]) return flatFile(defs[n.name].node, defs, file, depth + 1);
    const f = file(n.name);
    return f ? { path: f, zoom: 1 } : null;
  }
  if (n.k === "xform" && !n.size && n.yzoom === undefined) {
    const inner = flatFile(n.n, defs, file, depth + 1);
    if (!inner) return null;
    return { path: inner.path, zoom: inner.zoom * (n.zoom ?? 1) * Math.abs(n.xzoom ?? 1), solid: n.solid ?? inner.solid };
  }
  return null;
}

/** Propiedades de posición que trae la definición de la imagen (`image x:` con ATL). */
function placeOf(n: SpriteNode, defs: Record<string, { node: SpriteNode }>, depth = 0): Props {
  if (depth > 8) return {};
  if (n.k === "xform") return { ...placeOf(n.n, defs, depth + 1), ...(n.place ?? {}) };
  if (n.k === "ref" && defs[n.name]) return placeOf(defs[n.name].node, defs, depth + 1);
  return {};
}

/** `show ghost` con solo `ghost 1` en el mapa de imágenes. */
function byTag(map: Record<string, string> | undefined, image: string): string | null {
  if (!map) return null;
  const n = image.trim().split(/\s+/).join(" ") + " ";
  const k = Object.keys(map).filter((x) => x.startsWith(n)).sort()[0];
  return k ? map[k] : null;
}

/** `show expression Solid("#336")` / `Text("hola")`: displayables escritos directo en el `show`. */
function exprNode(image: string): SpriteNode | null {
  const c = /^(?:Solid|Color)\s*\(\s*["']([^"']+)["']/.exec(image);
  if (c) return { k: "color", color: c[1] };
  const t = /^Text\s*\(\s*(?:_\(\s*)?["']((?:[^"'\\]|\\.)*)["']/.exec(image);
  if (t) return { k: "text", text: t[1].replace(/\{[^}]*\}/g, "") };
  return null;
}
