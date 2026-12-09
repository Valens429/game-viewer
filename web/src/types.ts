// Tipos del análisis (IR) que produce el núcleo en Python.

export type Flags = {
  start: boolean;
  ending: boolean;
  subroutine: boolean;
  unreachable: boolean;
  has_menu: boolean;
};

export type BodyNode =
  | { t: "say"; line: number; who: string; text: string; attrs?: string[] | null; face?: string }
  | { t: "menu"; line: number; id: string; name: string | null; captions: BodyNode[]; choices: BodyChoice[] }
  | { t: "if"; line: number; branches: { cond: string | null; line: number; body: BodyNode[] }[] }
  | { t: "while"; line: number; cond: string; body: BodyNode[] }
  | { t: "jump" | "call"; line: number; target: string; text: string; dynamic: boolean }
  | { t: "screen"; line: number; screen: string; show: boolean }
  | { t: "return"; line: number; expr: string | null }
  | { t: "scene" | "show" | "hide"; line: number; image: string; at: string | null; with: string | null; layer?: string | null; tag?: string | null }
  | { t: "audio"; line: number; action: string; channel: string; file: string | null }
  | { t: "python"; line: number; code: string }
  | { t: "label"; line: number; name: string }
  | { t: "with"; line: number; expr: string }
  | { t: "other"; line: number; text: string };

export type BodyChoice = { id: string; text: string; cond: string | null; line: number; body: BodyNode[] };

export type Label = {
  name: string;
  /** Nombre para mostrar (RPG Maker: mapa, evento, evento común…). */
  title?: string | null;
  kind?: "start" | "map" | "page" | "common" | "troop" | "loop" | "local" | null;
  file: string;
  line: number;
  params: string | null;
  flags: Flags;
  lines: number;
  words: number;
  menus: number;
  speakers: string[];
  body: BodyNode[];
};

export type Character = {
  id: string;
  name: string;
  color: string;
  image: string | null;
  kind: string;
  defined: boolean;
  literal: boolean;
  file: string | null;
  line: number | null;
  lines: number;
  words: number;
  first: { label: string; file: string; line: number } | null;
  labels: { label: string; count: number }[];
};

export type Target = { target: string; type: string; conds: string[] };

export type Menu = {
  id: string;
  /** "map": qué evento del mapa activa el jugador (RPG Maker), no una decisión del guion. */
  kind?: "choice" | "map";
  name: string | null;
  label: string;
  file: string;
  line: number;
  caption: { who: string; text: string } | null;
  set_var: string | null;
  choices: {
    id: string;
    index: number;
    text: string;
    condition: string | null;
    line: number;
    effects: string[];
    targets: Target[];
    leads_to: string[] | null;
    offered: boolean | null;
    menu_reached: boolean | null;
  }[];
};

export type RouteStep =
  | { t: "choice"; menu: string; choice: string; text: string; label: string; assumed?: string }
  | { t: "assume"; cond: string; value: boolean; label: string }
  | { t: "screen"; screen: string; target: string; label: string };

export type Routes = {
  complete: boolean;
  reason: string | null;
  steps: number;
  states: number;
  entry: string | null;
  endings: {
    label: string;
    count: number;
    min_choices: number;
    examples: { steps: RouteStep[]; vars: Record<string, unknown>; reason: string }[];
  }[];
  choices: Record<string, { endings: string[]; offered: boolean; menu_reached: boolean }>;
  dead_ends: { label: string | null; line: number; reason: string }[];
};

export type VarLoc = {
  label: string;
  file: string;
  line: number;
  expr: string;
  op?: string;
  via?: string;
  choice_id?: string | null;
};

export type Variable = {
  name: string;
  /** Nombre original (RPG Maker: "Interruptor 0003: Puerta abierta"). */
  title?: string | null;
  kind: "default" | "define" | "persistent" | "implicit";
  default: string | null;
  file: string | null;
  line: number | null;
  writes: VarLoc[];
  reads: VarLoc[];
};

export type GraphNode = {
  id: string;
  kind: "label" | "menu" | "end" | "return" | "dynamic" | "missing";
  label: string;
  title?: string | null;
  /** RPG Maker: tipo de label (map, page, common…). */
  rm?: string;
  file: string | null;
  line?: number;
  parent?: string;
  flags?: Flags;
  words?: number;
  lines?: number;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  type: "jump" | "call" | "fallthrough" | "menu" | "screen" | "return" | "end";
  conds: string[];
  choice: string | null;
  choice_id: string | null;
};

export type Dialogue = {
  label: string;
  file: string;
  line: number;
  who: string | null;
  text: string;
  kind: "say" | "caption" | "choice";
  choice_id?: string;
};

export type Warning = { level: "info" | "warning" | "error"; message: string; file: string | null; line: number | null };

export type SpriteNode =
  | { k: "file"; path: string }
  | { k: "ref"; name: string }
  | { k: "null" }
  | { k: "unknown"; text: string }
  | { k: "color"; color: string; size?: [number, number] }
  | { k: "text"; text: string | null }
  | { k: "xform"; n: SpriteNode; zoom?: number; xzoom?: number; yzoom?: number; size?: [number, number]; solid?: string; place?: Record<string, string> }
  | { k: "switch"; cases: { cond: string; n: SpriteNode }[]; auto?: boolean }
  | { k: "comp"; size: [number, number] | null; layers: { pos: [number, number]; n: SpriteNode }[] }
  | {
      k: "layered";
      always: SpriteNode[];
      groups: { name: string; attrs: { name: string; default: boolean; n: SpriteNode }[] }[];
    };

export type SpriteData = {
  /** Propiedades de los `transform nombre:` del juego (valores como texto: "0.5" fracción, "100" píxeles). */
  transforms?: Record<string, Record<string, string>>;
  pos_alias?: Record<string, string>;
  /** Resolución del juego. */
  screen?: [number, number];
  defs: Record<string, { file: string; line: number; node: SpriteNode }>;
  characters: {
    tag: string;
    dolls: string[];
    parts: string[];
    vars: Record<string, (string | number | boolean | null)[]>;
    files: string[];
    extras: string[];
  }[];
};

export type Analysis = {
  schema: number;
  game: {
    engine?: "rpgmaker" | "renpy";
    engine_version?: string | null;
    name: string;
    version: string | null;
    build_name: string | null;
    renpy_version: string | null;
    origin: string;
    analyzed_at: string;
    analyzer_version: string;
    entry: string | null;
    source_path?: string | null;
  };
  stats: {
    words: number;
    dialogue_lines: number;
    reading_minutes: number;
    labels: number;
    maps?: number;
    events?: number;
    common_events?: number;
    menus: number;
    choices: number;
    characters: number;
    endings: number;
    variables: number;
    files_rpy: number;
    files_compiled: number;
    files_failed: number;
    archives: number;
    images_used: number;
    audio_used: number;
  };
  files: {
    path: string;
    title?: string | null;
    lines: number;
    size: number;
    compiled: boolean;
    archive: string | null;
    labels: number;
    lines_dialogue: number;
    words: number;
  }[];
  archives: { path: string; version: string | null; files: number; ok: boolean }[];
  characters: Character[];
  labels: Label[];
  menus: Menu[];
  variables: Variable[];
  endings: {
    label: string;
    node: string;
    reason: string;
    reachable: boolean;
    file: string | null;
    line: number | null;
    sim_routes: number | null;
  }[];
  graph: { nodes: GraphNode[]; edges: GraphEdge[] };
  dialogue: Dialogue[];
  assets: {
    images_used: { tag: string; count: number; scene: number; variants: { name: string; count: number }[]; labels: string[] }[];
    audio_used: { file: string; channel: string; count: number; labels: string[] }[];
    images_declared: { name: string; file: string; line: number }[];
    image_map: Record<string, string>;
    audio_map: Record<string, string>;
    sprites?: SpriteData;
    files: { image: string[]; audio: string[]; video: string[]; font: string[] };
  };
  routes: Routes | null;
  translations: { lang: string; files: number; dialogue: number; strings: number; coverage: number }[];
  screens: { name: string; file: string; line: number }[];
  warnings: Warning[];
};

export type AnalysisMeta = {
  id: string;
  name: string;
  version: string | null;
  origin: string;
  analyzed_at: string;
  words: number;
  labels: number;
  menus: number;
  endings: number;
  errors: number;
};
