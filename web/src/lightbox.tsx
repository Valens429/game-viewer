import { useEffect } from "react";
import { t } from "./i18n";

/** Visor a tamaño completo: se cierra con Esc o tocando fuera. Trae botón para descargar la imagen. */
export function Lightbox({ src, title, filename, onClose }: { src: string; title: string; filename: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label={title} onClick={onClose}>
      <div className="lb-box" onClick={(e) => e.stopPropagation()}>
        <div className="lb-bar">
          <span className="lb-title">{title}</span>
          <a className="btn-chip" href={src} download={filename}>
            {t("Descargar PNG")}
          </a>
          <button className="btn-chip" onClick={onClose}>
            {t("Cerrar")}
          </button>
        </div>
        <div className="lb-img">
          <img src={src} alt={title} />
        </div>
      </div>
    </div>
  );
}

/** ¿Algún ancestro (hasta `root`) está espejado en horizontal? (Ren'Py `xzoom=-1` → `scaleX(-1)`). */
function mirrored(el: HTMLElement, root: HTMLElement): boolean {
  let e: HTMLElement | null = el;
  while (e && e !== root) {
    if (e.style.transform.includes("scaleX(-1)")) return true;
    e = e.parentElement;
  }
  return false;
}

/**
 * Arma una imagen con las capas visibles dentro de `root`, en el orden del DOM (la de abajo primero),
 * en la posición y tamaño que tienen en pantalla. Las capas tintadas (color liso) no se incluyen.
 */
export async function composeToBlob(root: HTMLElement): Promise<Blob | null> {
  const imgs = Array.from(root.querySelectorAll("img")).filter((im) => {
    const cs = getComputedStyle(im);
    return im.complete && im.naturalWidth > 0 && cs.opacity !== "0" && cs.display !== "none";
  });
  if (imgs.length === 0) return null;
  const rects = imgs.map((im) => im.getBoundingClientRect());
  const left = Math.min(...rects.map((r) => r.left));
  const top = Math.min(...rects.map((r) => r.top));
  const right = Math.max(...rects.map((r) => r.right));
  const bottom = Math.max(...rects.map((r) => r.bottom));
  const S = 2; // doble resolución para que no se vea pixelado
  const cv = document.createElement("canvas");
  cv.width = Math.max(1, Math.ceil((right - left) * S));
  cv.height = Math.max(1, Math.ceil((bottom - top) * S));
  const ctx = cv.getContext("2d");
  if (!ctx) return null;
  imgs.forEach((im, i) => {
    const r = rects[i];
    const x = (r.left - left) * S;
    const y = (r.top - top) * S;
    const w = r.width * S;
    const h = r.height * S;
    ctx.save();
    if (mirrored(im, root)) {
      ctx.translate(x + w, y);
      ctx.scale(-1, 1);
      ctx.drawImage(im, 0, 0, w, h);
    } else {
      ctx.drawImage(im, x, y, w, h);
    }
    ctx.restore();
  });
  return new Promise((resolve) => cv.toBlob((b) => resolve(b), "image/png"));
}

/** Dispara la descarga de un blob como archivo. */
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
