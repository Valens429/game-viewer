// Un solo visor para cuatro motores. Al abrir un juego se detecta el motor y la interfaz toma su color:
// rosa para Ren'Py, azul para RPG Maker, rojo para GameMaker y ámbar para Clickteam Fusion (ver `[data-engine]` en styles.css).

export const APP_NAME = "Game Viewer";

export const ENGINES: Record<string, { name: string; color: string }> = {
  renpy: { name: "Ren'Py", color: "#e0508f" },
  rpgmaker: { name: "RPG Maker", color: "#4f8fe8" },
  gamemaker: { name: "GameMaker", color: "#e0504a" },
  clickteam: { name: "Clickteam Fusion", color: "#e8a23a" },
};

const NEUTRAL = "#7a84c9";

/** Pone el tema del motor (o el neutro, si no hay juego abierto) en la página y en el icono de la pestaña. */
export function applyEngine(engine: string | null | undefined) {
  const known = engine && ENGINES[engine] ? engine : null;
  if (known) document.documentElement.dataset.engine = known;
  else delete document.documentElement.dataset.engine;
  const color = known ? ENGINES[known].color : NEUTRAL;
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='7' fill='${color}'/><path d='M9 22V10h7a4 4 0 0 1 0 8h-7m7 0 5 4' stroke='white' stroke-width='3' fill='none' stroke-linecap='round' stroke-linejoin='round'/></svg>`;
  let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.href = "data:image/svg+xml," + encodeURIComponent(svg);
}

export function engineName(engine: string | null | undefined): string {
  return (engine && ENGINES[engine]?.name) || "";
}
