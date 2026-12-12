import { t } from "./i18n";
import { createContext, useContext, useMemo, type ReactNode } from "react";
import type { Analysis, Character, GraphNode, Label, Menu } from "./types";
import { href, navigate } from "./router";
import { STATIC_MODE } from "./browser/backend";

type Ctx = {
  data: Analysis;
  aid: string;
  chars: Map<string, Character>;
  labels: Map<string, Label>;
  nodes: Map<string, GraphNode>;
  menus: Map<string, Menu>;
  /** Archivo → nombre para mostrar (RPG Maker: el nombre del mapa). */
  fileTitles: Map<string, string>;
  link: (tab: string, arg?: string | null) => string;
  go: (tab: string, arg?: string | null) => void;
  /** URL para ver un archivo del juego, o null si no hay vista previa disponible. */
  assetUrl: (path: string) => string | null;
  /** Archivo de imagen para un nombre de imagen de Ren'Py ("bg aula", "mara feliz"). */
  imageFile: (name: string) => string | null;
  /** Archivo de audio para lo que se usa en `play` ("audio/x.ogg", audio.x). */
  audioFile: (ref: string) => string | null;
};

const AnalysisCtx = createContext<Ctx | null>(null);

export function AnalysisProvider({ data, aid, children }: { data: Analysis; aid: string; children: ReactNode }) {
  const value = useMemo<Ctx>(() => {
    const link = (tab: string, arg?: string | null) => href(aid, tab, arg);
    const canPreview = (STATIC_MODE || !!data.game.source_path) && !aid.startsWith("local-");
    const imap = data.assets.image_map ?? {};
    const amap = data.assets.audio_map ?? {};
    return {
      assetUrl: (path) => (canPreview ? `/api/analyses/${aid}/asset?path=${encodeURIComponent(path)}` : null),
      imageFile: (name) => {
        const n = name.trim().toLowerCase();
        return imap[n] ?? imap[name] ?? null;
      },
      audioFile: (ref) => {
        const clean = ref.trim().replace(/^["'`]|["'`]$/g, "");
        return amap[clean] ?? null;
      },
      data,
      aid,
      chars: new Map(data.characters.map((c) => [c.id, c])),
      labels: new Map(data.labels.map((l) => [l.name, l])),
      nodes: new Map(data.graph.nodes.map((n) => [n.id, n])),
      menus: new Map(data.menus.map((m) => [m.id, m])),
      fileTitles: new Map(data.files.filter((f) => f.title).map((f) => [f.path, f.title as string])),
      link,
      go: (tab, arg) => navigate(link(tab, arg)),
    };
  }, [data, aid]);
  return <AnalysisCtx.Provider value={value}>{children}</AnalysisCtx.Provider>;
}

export function useAnalysis(): Ctx {
  const v = useContext(AnalysisCtx);
  if (!v) throw new Error("useAnalysis fuera de AnalysisProvider");
  return v;
}

/** Nombre para mostrar de una label: en RPG Maker, "Pueblo › Mara (página 1)"; en Ren'Py, su nombre. */
export function labelTitle(ctx: Ctx, name: string | null | undefined): string {
  if (!name) return "";
  const l = ctx.labels.get(name);
  if (!l?.title) return name;
  if (l.kind === "page" || l.kind === "loop" || l.kind === "local") {
    const map = ctx.fileTitles.get(l.file);
    return map ? `${map} › ${l.title}` : l.title;
  }
  return l.title;
}

/** Texto legible para un id de nodo del grafo (label, decisión, final...). */
export function nodeName(ctx: Ctx, id: string): string {
  const n = ctx.nodes.get(id);
  if (!n) return id;
  switch (n.kind) {
    case "menu":
      return `◆ ${n.label}`;
    case "end":
      return `${t("Fin")} (${labelTitle(ctx, n.parent)})`;
    case "return":
      return `return (${labelTitle(ctx, n.parent)})`;
    case "dynamic":
      return `¿${n.label}?`;
    case "missing":
      return `${n.label} (${t("no existe")})`;
    case "label":
      return labelTitle(ctx, n.id);
    default:
      return n.label;
  }
}

/** La label a la que pertenece un nodo (para abrir su guion). */
export function nodeLabel(ctx: Ctx, id: string): string | null {
  const n = ctx.nodes.get(id);
  if (!n) return null;
  if (n.kind === "label") return n.id;
  return n.parent ?? null;
}
