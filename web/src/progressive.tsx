import { useEffect, useRef, useState } from "react";

/** Muestra una lista de a tandas: devuelve cuántos elementos dibujar y un `ref` para un marcador al final.
 *  Cuando el marcador se acerca a la pantalla, se suma otra tanda. Si cambia `resetKey`, vuelve a empezar. */
export function useProgressive(total: number, step = 48, resetKey: unknown = null) {
  const [count, setCount] = useState(step);
  const sentinel = useRef<HTMLDivElement | null>(null);
  useEffect(() => setCount(step), [resetKey, step]);
  const more = count < total;
  useEffect(() => {
    const el = sentinel.current;
    if (!el || !more) return;
    // el contenedor que scrollea (no la ventana): así `rootMargin` adelanta la carga también dentro de él
    let root: HTMLElement | null = el.parentElement;
    while (root && !/auto|scroll/.test(getComputedStyle(root).overflowY)) root = root.parentElement;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setCount((c) => Math.min(total, c + step));
      },
      { root, rootMargin: "600px 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [more, count, total, step]);
  return { count: Math.min(count, total), more, sentinel };
}

/** Marcador de "hay más": se pone después de la lista que se carga de a poco. */
export function MoreMarker({ sentinel, shown, total, label }: { sentinel: React.RefObject<HTMLDivElement | null>; shown: number; total: number; label: string }) {
  return (
    <div ref={sentinel} className="muted small" style={{ padding: "10px 0", textAlign: "center" }}>
      {label.replace("{shown}", String(shown)).replace("{total}", String(total))}
    </div>
  );
}
