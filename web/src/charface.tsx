import { useEffect, useMemo, useRef, useState } from "react";
import { parseDefault, type Env } from "./pyeval";
import { realPath, SpriteView, spriteName } from "./sprites";
import { useAnalysis } from "./store";
import type { Character } from "./types";

/** La cara de un personaje de Ren'Py: su imagen lateral (`side tag …`) o, si no hay, su sprite recortado a la cabeza. */
type Face = { kind: "file"; url: string; side: boolean } | { kind: "sprite"; name: string };

/** Variables con su valor inicial, para armar los sprites que dependen de ellas. */
function useDefaultEnv(): Env {
  const { data } = useAnalysis();
  return useMemo(() => {
    const env: Env = {};
    for (const v of data.variables) {
      const d = parseDefault(v.default);
      if (d !== undefined) env[v.name] = d;
    }
    return env;
  }, [data.variables]);
}

export function useRenpyFace(c: Character): Face | null {
  const { data, assetUrl, imageFile } = useAnalysis();
  return useMemo(() => {
    const a = data.assets;
    const sp = a.sprites;
    if (c.id === "narrator") return null;
    // el nombre de la imagen no siempre es el `image=` del personaje: muchos juegos usan el nombre ("Sora" → `sora`) y el id es la variable (`s`)
    const tags = [...new Set([c.image, c.name, c.id].map((x) => (x ?? "").trim().split(/\s+/)[0].toLowerCase().replace(/[^\p{L}\p{N}_]/gu, "")).filter(Boolean))];
    const names = new Set<string>([...Object.keys(sp?.defs ?? {}), ...Object.keys(a.image_map ?? {})]);
    const startsWith = (pre: string) => [...names].filter((n) => n.toLowerCase().startsWith(pre)).sort();

    const resolve = (name: string, side: boolean): Face | null => {
      const sn = spriteName(name, sp?.defs);
      if (sn && !side) return { kind: "sprite", name: sn };
      const f = imageFile(name) ?? (sn ? imageFile(sn) : null);
      const url = f ? assetUrl(realPath(a.files.image, f)) : null;
      if (url) return { kind: "file", url, side };
      return sn ? { kind: "sprite", name: sn } : null;
    };

    for (const tag of tags) {
      // 1) la imagen lateral que trae Ren'Py para quien habla: `image side eileen happy`
      for (const n of [...startsWith(`side ${tag} `), ...startsWith(`side ${tag}`)]) {
        const r = resolve(n, true);
        if (r) return r;
      }
      // 2) el sprite que más se muestra con ese nombre (sin contar fondos)
      const used = a.images_used.find((u) => u.tag.toLowerCase() === tag);
      if (used && used.scene < used.count) {
        for (const v of used.variants) {
          const r = resolve(v.name === "(base)" ? used.tag : `${used.tag} ${v.name}`, false);
          if (r) return r;
        }
      }
      // 3) cualquier imagen declarada o encontrada con ese nombre
      for (const n of [...startsWith(`${tag} `), ...(names.has(tag) ? [tag] : [])]) {
        const r = resolve(n, false);
        if (r) return r;
      }
    }
    return null;
  }, [data, c, assetUrl, imageFile]);
}

type Crop = { x: number; y: number; hs: number };
const cropCache = new Map<string, Crop>();

/** Caja (en px naturales) donde la imagen no es transparente, mirando una copia reducida. */
function alphaBox(img: HTMLImageElement): { l: number; t: number; r: number; b: number } | null {
  const W = img.naturalWidth, H = img.naturalHeight;
  if (!W || !H) return null;
  const k = Math.min(1, 64 / W);
  const cw = Math.max(1, Math.round(W * k)), ch = Math.max(1, Math.round(H * k));
  const cv = document.createElement("canvas");
  cv.width = cw;
  cv.height = ch;
  const cx = cv.getContext("2d", { willReadFrequently: true });
  if (!cx) return null;
  cx.drawImage(img, 0, 0, cw, ch);
  let d: Uint8ClampedArray;
  try { d = cx.getImageData(0, 0, cw, ch).data; } catch { return null; }
  let l = cw, t = ch, r = -1, b = -1;
  for (let y = 0; y < ch; y++)
    for (let x = 0; x < cw; x++)
      if (d[(y * cw + x) * 4 + 3] > 24) {
        if (x < l) l = x;
        if (x > r) r = x;
        if (y < t) t = y;
        if (y > b) b = y;
      }
  if (r < 0) return null;
  return { l: l / k, t: t / k, r: (r + 1) / k, b: (b + 1) / k };
}

/** Los sprites de cuerpo entero tienen mucho margen transparente: se mide lo dibujado y se recorta la cabeza. */
function Measure({ children, onCrop }: { children: React.ReactNode; onCrop: (c: Crop) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let tries = 0;
    const id = window.setInterval(() => {
      const root = ref.current;
      if (!root) return;
      const imgs = [...root.querySelectorAll("img")];
      tries++;
      const ready = imgs.length > 0 && imgs.every((i) => i.complete);
      if (!ready && tries < 60) return;
      window.clearInterval(id);
      const rr = (root.firstElementChild ?? root).getBoundingClientRect();
      let l = 1e9, t = 1e9, r = -1e9, b = -1e9;
      for (const im of imgs) {
        const box = alphaBox(im);
        if (!box) continue;
        const q = im.getBoundingClientRect();
        const fx = q.width / im.naturalWidth, fy = q.height / im.naturalHeight;
        l = Math.min(l, q.left - rr.left + box.l * fx);
        r = Math.max(r, q.left - rr.left + box.r * fx);
        t = Math.min(t, q.top - rr.top + box.t * fy);
        b = Math.max(b, q.top - rr.top + box.b * fy);
      }
      if (r <= l || b <= t) { onCrop({ x: 0, y: 0, hs: Math.max(rr.width, 1) }); return; }
      const bw = r - l, bh = b - t;
      const hs = bh <= bw * 1.2 ? Math.max(bw, bh) : Math.min(bw, bh * 0.5);
      onCrop({ x: (l + r) / 2 - hs / 2, y: t, hs });
    }, 120);
    return () => window.clearInterval(id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div ref={ref} style={{ position: "fixed", left: -99999, top: 0, visibility: "hidden", pointerEvents: "none" }}>
      {children}
    </div>
  );
}

/** Recuadro con la cara. `size` en px. */
export function CharFace({ c, size }: { c: Character; size: number }) {
  const face = useRenpyFace(c);
  const env = useDefaultEnv();
  const key = face ? (face.kind === "file" ? face.url : face.name) : "";
  const [crop, setCrop] = useState<Crop | null>(cropCache.get(key) ?? null);
  useEffect(() => { setCrop(cropCache.get(key) ?? null); }, [key]);
  if (!face) return null;
  const box = {
    width: size, height: size, borderRadius: "50%", border: `2px solid ${c.color}`, overflow: "hidden",
    position: "relative" as const, background: "#2b3345", flexShrink: 0, boxSizing: "border-box" as const,
  };
  if (face.kind === "file" && face.side)
    return (
      <div style={box}>
        <img src={face.url} alt="" draggable={false} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
      </div>
    );
  if (!crop) {
    return (
      <div style={box}>
        <Measure
          onCrop={(cr) => {
            cropCache.set(key, cr);
            setCrop(cr);
          }}
        >
          {face.kind === "sprite" ? <SpriteView name={face.name} env={env} scale={1} /> : <div><img src={face.url} alt="" draggable={false} style={{ display: "block", maxWidth: "none" }} /></div>}
        </Measure>
      </div>
    );
  }
  const inner = size - 4;
  const s = inner / crop.hs;
  return (
    <div style={box}>
      <div style={{ position: "absolute", left: -crop.x * s, top: -crop.y * s }}>
        {face.kind === "file" ? (
          <img src={face.url} alt="" draggable={false} style={{ display: "block", maxWidth: "none", transformOrigin: "0 0", transform: `scale(${s})` }} />
        ) : (
          <SpriteView name={face.name} env={env} scale={s} />
        )}
      </div>
    </div>
  );
}
