import { useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import type { FontData } from "../types";

/** El cuadro de diálogo del juego, a escala, con la letra y el tamaño que van a ir en el parche. */
export default function TranslateFontPreview({ aid, lang, data, scale }: { aid: string; lang: string; data: FontData; scale: number }) {
  const [family, setFamily] = useState("sans-serif");
  const [approx, setApprox] = useState(false);
  const [overflow, setOverflow] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);
  const chosen = data.selected;
  const { width, size, line, box: height, leading } = data.view;
  const text = data.sample || t("Así se van a ver los diálogos. ¿Se leen bien las tildes? ¡Áéíóú, ñ!");

  useEffect(() => {
    let face: FontFace | null = null;
    let live = true;
    setFamily("sans-serif");
    setApprox(false);
    fetch(`/api/analyses/${aid}/translation/font/file?lang=${lang}`)
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject()))
      .then((bytes) => new FontFace(`gv-preview-${Date.now()}`, bytes).load())
      .then((loaded) => {
        if (!live) return;
        face = loaded;
        document.fonts.add(loaded);
        setFamily(loaded.family);
      })
      .catch(() => live && setApprox(true));
    return () => {
      live = false;
      if (face) document.fonts.delete(face);
    };
  }, [aid, lang, chosen?.id, chosen?.name]);

  useEffect(() => {
    const el = box.current;
    if (el) setOverflow(el.scrollHeight > el.clientHeight + 1);
  }, [family, scale, text]);

  // todo en proporción al ancho del juego, para que se vea igual en cualquier pantalla
  const part = (px: number) => `${(px / width) * 100}cqw`;

  return (
    <>
      <div style={{ containerType: "inline-size", maxWidth: 760, background: "#111", border: "1px solid #555", borderRadius: 6, margin: "10px 0 4px" }}>
        <div
          ref={box}
          style={{
            width: part(line),
            height: part(height),
            margin: `${part(size)} auto`,
            overflow: "hidden",
            color: "#fff",
            fontFamily: family,
            fontSize: part(size * scale),
            lineHeight: leading,
            whiteSpace: "pre-wrap",
          }}
        >
          {text}
        </div>
      </div>
      {overflow && <p className="err small">{t("El texto más largo no entra en el cuadro: bajá el tamaño.")}</p>}
      <p className="muted small">
        {t(data.sample ? "Vista aproximada, con tu traducción más larga." : "Vista aproximada.")}
        {approx && ` ${t("La letra del juego no se puede mostrar: se usa una parecida.")}`}
      </p>
    </>
  );
}
