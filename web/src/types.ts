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
  | { t: "menu"; line: number; id: string; name: string | null; kind?: "choice" | "map"; captions: BodyNode[]; choices: BodyChoice[] }
  | { t: "if"; line: number; branches: { cond: string | null; line: number; body: BodyNode[] }[] }
  | { t: "while"; line: number; cond: string; body: BodyNode[] }
  | { t: "jump" | "call"; line: number; target: string; text: string; dynamic: boolean }
  | { t: "screen"; line: number; screen: string; show: boolean }
  | { t: "return"; line: number; expr: string | null }
  | { t: "scene" | "show" | "hide"; line: number; image: string; at: string | null; with: string | null; layer?: string | null; tag?: string | null; zorder?: number | null }
  | { t: "audio"; line: number; action: string; channel: string; file: string | null }
  | { t: "python"; line: number; code: string }
  | { t: "label"; line: number; name: string }
  | { t: "with"; line: number; expr: string }
  | { t: "other"; line: number; text: string };

export type BodyChoice = { id: string; text: string; cond: string | null; line: number; body: BodyNode[]; ref?: MapChoiceRef };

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

export type MapChoiceRef = {
  room: string;
  object: string;
  event: string;
  trigger: "action" | "collision" | "input" | "timer" | "auto" | "other";
  /** RPG Maker: número de mapa y nombre corto del disparador. */
  mapId?: number;
  label?: string;
  instances: { id: number | null; x: number | null; y: number | null }[];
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
    /** Menú "map": dónde está lo que activa la opción (para dibujarla sobre el mapa). */
    ref?: MapChoiceRef;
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

export type TranslationEntry = {
  id: string;
  source: string;
  target: string;
  kind: string;
  file: string;
  speaker: string | null;
  count: number;
  status: "pendiente" | "traducida" | "problema";
  problems: string[];
};

export type TranslationData = { engine: string; warnings: string[]; entries: TranslationEntry[] };

export type Translator = { id: string; name: string; needs_key: boolean; takes_key: boolean; key: string | null; llm: boolean; models: string[]; url: string | null };

export type TranslationJob = { running: boolean; done: number; total: number; error: string | null; cancelled: boolean; waiting: number; skipped: number };
export type FontData = {
  scale: number;
  resizable: boolean;
  view: { width: number; height: number; size: number; line: number; box: number; leading: number };
  sample: string; selected: { id: string; name: string; missing: string[] } | null; game: { file: string; missing: string[] }[]; builtin: boolean; system: { id: string; name: string }[] };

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

export type InventoryRow = { id: number; name: string; var: string; icon: number | null; key: boolean };
/** RPG Maker: todo lo que el grupo puede llevar (base de datos), cada cosa ligada a la variable que la cuenta. */
export type Inventory = { gold: { var: string; currency: string | null }; items: InventoryRow[]; weapons: InventoryRow[]; armors: InventoryRow[] };

export type Analysis = {
  schema: number;
  inventory?: Inventory | null;
  game: {
    engine?: "rpgmaker" | "renpy" | "gamemaker" | "clickteam";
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
  /** Solo en juegos de GameMaker: lo que se leyó del data.win. */
  gamemaker?: GmInfo;
  /** Solo en juegos de Clickteam Fusion: lo que se leyó del .exe / .ccn. */
  clickteam?: CfInfo;
};

export type CfInstance = {
  id: number;
  object: number;
  name: string | null;
  type: string | null;
  x: number;
  y: number;
  w: number | null;
  h: number | null;
  layer: number;
  image: string | null;
  text: string | null;
  color: number[] | null;
  font?: { size: number; bold: boolean; italic: boolean; face: string } | null;
  path?: { steps: { speed: number; dx: number; dy: number; length: number; pause: number }[]; start: boolean; loop: boolean; reverse: boolean; speed: number } | null;
  align?: number;
  digits?: string[] | null;
  ext?: "button" | "edit" | null;
  caption?: string | null;
  ext_font?: [number, string] | null; // 0 izquierda, 1 centro, 2 derecha
  hidden?: boolean; // el frame lo esconde al empezar (acción "hacerse invisible")
};

export type CfEventsColumn = { key: string; name: string; kind: "sys" | "obj"; type?: string | null; image: string | null };
export type CfEventsRow = {
  n: number;
  conditions: { text: string; col: string }[];
  actions: { text: string; col: string }[];
};
/** Un grupo de eventos de Fusion (con título, se puede plegar); contiene filas y otros grupos. */
export type CfEventsGroup = { group: string; rows: CfEventsNode[] };
export type CfEventsNode = CfEventsRow | CfEventsGroup;
export type CfEvents = { index: number; name: string; columns: CfEventsColumn[]; rows: CfEventsNode[]; total: number };

export type CfFrame = {
  index: number;
  name: string;
  width: number;
  height: number;
  background: number[];
  layers: { name: string; flags: number; x: number; y: number }[];
  instances: CfInstance[];
};

export type CfInfo = {
  kind: "clickteam";
  name: string;
  author: string;
  copyright: string;
  editor_file: string;
  target_file: string;
  unicode: boolean;
  build: number;
  runtime: string;
  window: { width: number; height: number };
  counts: { frames: number; images: number; sounds?: number; musics?: number; fonts?: number };
  frames: { index: number; name: string; width: number; height: number; background: number[]; instances: number }[];
  images: { handle: number; width: number; height: number; mode: number; file: string }[];
};

export type GmSprite = {
  name: string;
  width: number;
  height: number;
  origin: [number, number];
  frames: number;
  kind: string;
  speed: number | null;
  file: string | null;
};

export type GmRoomInstance = {
  id: number;
  object: string | null;
  sprite: string | null;
  visible: boolean;
  x: number;
  y: number;
  sx: number;
  sy: number;
  rot: number;
  color: number[];
  frame: number;
  speed: number;
  creation_code: boolean;
  name?: string;
};

export type GmLayer = {
  name: string;
  id: number;
  type: string;
  depth: number;
  x: number;
  y: number;
  hspeed: number;
  vspeed: number;
  visible: boolean;
  background?: {
    visible: boolean; foreground: boolean; sprite: string | null; image?: string | null; htiled: boolean; vtiled: boolean;
    stretch: boolean; color: number[]; frame: number; speed: number;
  };
  instances?: number[];
  assets?: {
    tiles: { x: number; y: number; source: string | null; file: string | null; sx: number; sy: number; w: number; h: number; depth: number; scale: [number, number]; color: number[] }[];
    sprites: { name: string | null; sprite: string | null; x: number; y: number; sx: number; sy: number; color: number[]; frame: number; rot: number }[];
  };
  tiles?: {
    tileset: string | null; file: string | null; tile: [number, number] | null; border: [number, number];
    columns: number; w: number; h: number; data: number[]; origin?: [number, number]; step?: [number, number];
  };
};

export type GmRoom = {
  name: string;
  caption: string | null;
  width: number;
  height: number;
  speed: number;
  persistent: boolean;
  color: number[] | null;
  creation_code: boolean;
  views_enabled: boolean;
  views: { x: number; y: number; w: number; h: number; port: number[] }[];
  layers: GmLayer[];
  instances: GmRoomInstance[];
  warnings: string[];
};

export type GmCodeEntry = { name: string; kind: "object" | "script" | "room" | "timeline" | "other"; owner: string; event: string };
export type GmCode = GmCodeEntry & {
  source: "project" | "bytecode";
  file?: string;
  text: string;
  warnings: string[];
  unresolved: number;
};

export type GmInfo = {
  file: string;
  source?: "project";
  name: string | null;
  internal_name: string | null;
  bytecode: number | null;
  version: string;
  version_guess: string | null;
  yyc: boolean;
  debug: boolean | null;
  window: [number, number] | null;
  steam_app_id: number | null;
  chunks: Record<string, number>;
  counts: {
    sprites: number; backgrounds: number; fonts: number; sounds: number; rooms: number; objects: number;
    scripts: number; code: number; strings: number; textures: number; external_textures: number;
  };
  start_room: string | null;
  room_order: string[];
  rooms: { name: string; caption: string | null; width: number; height: number }[];
  objects: { name: string; sprite: string | null; visible: boolean; parent?: string | null; events?: string[] }[];
  scripts: string[];
  sprites: GmSprite[];
  backgrounds: { name: string; tile: [number, number] | null; file: string | null }[];
  fonts: { name: string; display: string | null; size: number | null; file: string | null }[];
  sounds: { name: string; file: string | null; source: string | null; group: string; embedded: boolean; volume: number | null }[];
  audio_groups: string[];
  textures: { index: number; width: number | null; height: number | null; external: string | null; file: string }[];
  code_error?: string | null;
  /** El sistema de diálogo detectado en el código: lo elegido y los demás candidatos. */
  dialog?: { chosen: GmDialogCandidate[]; candidates: GmDialogCandidate[] };
};

export type GmDialogCandidate = {
  kind: "function" | "array";
  name: string;
  count: number;
  text_arg?: number;
  speaker_arg?: number | null;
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
