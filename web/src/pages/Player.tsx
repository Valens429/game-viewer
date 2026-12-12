import { t as tr } from "../i18n";
import { useEffect, useMemo, useRef, useState } from "react";
import { evalBool, evaluate, execPython, parseDefault, repr, type Env, type Py } from "../pyeval";
import MapStage, { type MapMemory } from "../MapStage";
import { useGmScene, useRmScene, type Opt } from "../mapScenes";
import { RMMapView } from "../rmmap";
import { BUILTIN_AT, Placed } from "../sprites";
import { useAnalysis } from "../store";
import type { BodyChoice, BodyNode, Inventory, Label } from "../types";
import { stripTags } from "../util";

/**
 * Reproductor: corre el guion en el navegador desde una label, con las imágenes del juego.
 * No ejecuta código del juego: interpreta diálogos, menús, saltos y asignaciones simples;
 * lo que no puede calcular (condiciones raras, pantallas, saltos dinámicos) te lo pregunta.
 */

const NO_CHOICES: never[] = [];

type Frame = { nodes: BodyNode[]; i: number; label: string; kind: "label" | "block"; call: boolean };
/** Una imagen en pantalla: [tag, imagen, posición, capa]. La capa "master" es la de siempre. */
type Shown = [string, string, string?, string?, number?];
type Layers = { scene: string | null; sceneAt?: string | null; shows: Shown[] };
const layerOf = (x: Shown) => x[3] ?? "master";

type Pending =
  | { t: "say"; who: string | null; color: string | null; text: string; label: string; line: number; face?: string }
  | { t: "menu"; caption: string | null; capWho?: string | null; capColor?: string | null; capFace?: string; choices: { c: BodyChoice; ok: boolean | null }[]; label: string; line: number; map?: boolean }
  | { t: "ask"; cond: string; label: string; line: number; node: BodyNode; branch: number }
  | { t: "jump"; expr: string; guess: string | null; label: string; line: number; call: boolean }
  | { t: "screen"; screen: string; label: string; line: number }
  | { t: "end"; reason: string; label: string | null };

type State = {
  env: Env;
  stack: Frame[];
  layers: Layers;
  music: string | null;
  pending: Pending;
  log: { who: string | null; text: string }[];
  /** Si la pantalla inicial se armó con lo que dejó otra label (al empezar a mitad de capítulo). */
  inferred?: string | null;
};

const MAX_RUN = 20000;

/** Aviso de "cambió una variable" que aparece en una esquina del escenario. */
type Toast = { id: number; name: string; from: Py | undefined; to: Py | undefined };

function sameVal(a: Py | undefined, b: Py | undefined): boolean {
  if (a === b) return true;
  if (a === undefined || b === undefined) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Qué cambió entre dos estados, solo variables del juego (no `define`, internas ni sentinelas). */
function diffEnv(a: Env, b: Env, watch: Set<string>): [string, Py | undefined, Py | undefined][] {
  const out: [string, Py | undefined, Py | undefined][] = [];
  for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (!watch.has(k) || sameVal(a[k], b[k])) continue;
    const v = b[k];
    // solo números y verdadero/falso (puntos, flags): los textos y posiciones de sprites cambian todo el tiempo
    const simple = (x: Py | undefined) => typeof x === "number" || typeof x === "boolean";
    if (!simple(a[k]) && !simple(v)) continue;
    out.push([k, a[k], v]);
  }
  return out;
}
/** Posición horizontal (en %) de los nombres de posición más comunes. */

function clone(s: State): State {
  return {
    env: structuredClone(s.env),
    stack: s.stack.map((f) => ({ ...f })),
    layers: { scene: s.layers.scene, sceneAt: s.layers.sceneAt, shows: s.layers.shows.map((x) => [...x] as Shown) },
    music: s.music,
    pending: s.pending,
    log: s.log,
    inferred: s.inferred,
  };
}

function interpolate(text: string, env: Env): string {
  return text
    .replace(/\[\[/g, "\u0001")
    .replace(/\[([^[\]\u0001]+)\]/g, (m, expr: string) => {
      try {
        return repr(evaluate(expr.split("!")[0].split(":")[0], env), true);
      } catch {
        return m;
      }
    })
    .replace(/\u0001/g, "[[");
}

class Machine {
  /** Respuesta automática a las condiciones que no se pueden calcular (Ctrl + Sí/No); null = preguntar. */
  auto: boolean | "skip" | null = null;
  constructor(
    private labels: Map<string, Label>,
    private nextLabel: Map<string, string | null>,
    private charName: (id: string) => { name: string | null; color: string | null; image: string | null },
  ) {}

  enterLabel(s: State, name: string, call: boolean): boolean {
    const l = this.labels.get(name);
    if (!l) return false;
    s.stack.push({ nodes: l.body, i: 0, label: name, kind: "label", call });
    return true;
  }

  jump(s: State, name: string): boolean {
    // un jump abandona los bloques de la label actual, pero respeta los call pendientes
    let call = false;
    while (s.stack.length) {
      const f = s.stack.pop()!;
      if (f.call) {
        call = true;
        break;
      }
    }
    return this.enterLabel(s, name, call);
  }

  ret(s: State) {
    while (s.stack.length) {
      const f = s.stack.pop()!;
      if (f.call) return true;
    }
    return false;
  }

  here(s: State) {
    const f = s.stack[s.stack.length - 1];
    return f ? f.label : null;
  }

  /** Sigue ejecutando hasta que haga falta que el usuario haga algo. */
  run(s: State): State {
    for (let n = 0; n < MAX_RUN; n++) {
      const f = s.stack[s.stack.length - 1];
      if (!f) {
        s.pending = { t: "end", reason: tr("El juego termina acá (return sin nadie que lo haya llamado)."), label: null };
        return s;
      }
      if (f.i >= f.nodes.length) {
        s.stack.pop();
        if (f.kind === "label") {
          // al terminar una label, Ren'Py sigue con la siguiente del mismo archivo
          const nx = this.nextLabel.get(f.label);
          if (nx && this.enterLabel(s, nx, f.call)) continue;
          if (f.call) continue;
          s.pending = { t: "end", reason: tr("La label {l} termina y no hay nada después.", { l: f.label }), label: f.label };
          return s;
        }
        continue;
      }
      const node = f.nodes[f.i];
      const stop = this.step(s, f, node);
      if (stop) {
        // Ctrl + Sí/No: las condiciones que no se pueden calcular se contestan solas con esa respuesta
        if (s.pending.t === "ask" && this.auto !== null) {
          while (this.applyAnswer(s, this.auto));
          continue;
        }
        return s;
      }
    }
    s.pending = { t: "end", reason: tr("Se cortó: el guion da muchas vueltas sin mostrar nada (¿un bucle?)."), label: this.here(s) };
    return s;
  }

  /** Ejecuta un nodo. Devuelve true si hay que esperar al usuario. */
  step(s: State, f: Frame, node: BodyNode): boolean {
    const label = f.label;
    switch (node.t) {
      case "say": {
        f.i++;
        const narr = !node.who || node.who === "narrator" || node.who === "centered";
        const ch = narr ? null : this.charName(node.who);
        if (ch?.image && node.attrs?.length) this.show(s, `${ch.image} ${node.attrs.join(" ")}`);
        const text = stripTags(interpolate(node.text, s.env)).trim();
        // pausas del estilo "{w=1}{nw}" o líneas vacías: no hay nada que leer
        if (!text) return false;
        const who = narr ? null : ch?.name ?? node.who;
        s.pending = { t: "say", who, color: ch?.color ?? null, text, label, line: node.line, face: node.face };
        s.log = [...s.log.slice(-300), { who, text }];
        return true;
      }
      case "menu": {
        f.i++;
        const capNode = [...node.captions].reverse().find((c) => c.t === "say");
        const caption = capNode && capNode.t === "say" ? stripTags(interpolate(capNode.text, s.env)) : null;
        const choices = node.choices.map((c) => {
          if (!c.cond) return { c, ok: true as boolean | null };
          try {
            return { c, ok: evalBool(c.cond, s.env) as boolean | null };
          } catch {
            return { c, ok: null };
          }
        });
        const capCh = capNode && capNode.t === "say" && capNode.who && capNode.who !== "narrator" ? this.charName(capNode.who) : null;
        s.pending = {
          t: "menu", caption, choices, label, line: node.line, map: node.kind === "map",
          capWho: capCh?.name ?? null, capColor: capCh?.color ?? null, capFace: capNode && capNode.t === "say" ? capNode.face : undefined,
        };
        return true;
      }
      case "if":
        return this.branch(s, f, node, 0);
      case "while": {
        let ok: boolean;
        try {
          ok = evalBool(node.cond, s.env);
        } catch {
          s.pending = { t: "ask", cond: node.cond, label, line: node.line, node, branch: 0 };
          return true;
        }
        if (ok) s.stack.push({ nodes: node.body, i: 0, label, kind: "block", call: false });
        else f.i++;
        return false;
      }
      case "jump":
      case "call": {
        f.i++;
        const call = node.t === "call";
        if (node.dynamic) {
          let guess: string | null = null;
          try {
            const v = evaluate(node.text.replace(/^expression\s+/, ""), s.env);
            if (typeof v === "string" && this.labels.has(v)) guess = v;
          } catch {
            /* se pregunta */
          }
          s.pending = { t: "jump", expr: node.text, guess, label, line: node.line, call };
          return true;
        }
        if (call) {
          if (!this.enterLabel(s, node.target, true)) return this.missing(s, node.target, label);
        } else if (!this.jump(s, node.target)) return this.missing(s, node.target, label);
        return false;
      }
      case "return":
        f.i++;
        if (!this.ret(s)) {
          s.pending = { t: "end", reason: tr("return en {l}: el juego vuelve al menú principal (fin de la partida).", { l: label }), label };
          return true;
        }
        return false;
      case "scene":
      case "show":
      case "hide":
        f.i++;
        this.visual(s, node);
        return false;
      case "audio":
        f.i++;
        if (node.channel === "music") {
          if (node.action === "play" || node.action === "queue") s.music = node.file;
          else if (node.action === "stop") s.music = null;
        }
        return false;
      case "screen":
        f.i++;
        if (node.show) return false;
        s.pending = { t: "screen", screen: node.screen, label, line: node.line };
        return true;
      case "python": {
        f.i++;
        const j = /renpy\.(jump|call)\(\s*["']([\w.]+)["']/.exec(node.code);
        const scr = /renpy\.call_screen\(\s*["']([\w.]+)["']/.exec(node.code);
        execPython(node.code, s.env);
        this.posShow(s, node.code);
        if (scr) {
          s.pending = { t: "screen", screen: scr[1], label, line: node.line };
          return true;
        }
        if (/renpy\.(full_restart|quit)\(/.test(node.code)) {
          s.pending = { t: "end", reason: tr("El juego se reinicia o se cierra acá."), label };
          return true;
        }
        if (j) {
          const ok = j[1] === "call" ? this.enterLabel(s, j[2], true) : this.jump(s, j[2]);
          if (!ok) return this.missing(s, j[2], label);
        }
        return false;
      }
      default:
        f.i++;
        return false;
    }
  }

  /** Evalúa un if desde la rama `from`. */
  branch(s: State, f: Frame, node: Extract<BodyNode, { t: "if" }>, from: number): boolean {
    for (let b = from; b < node.branches.length; b++) {
      const br = node.branches[b];
      let ok = true;
      if (br.cond) {
        try {
          ok = evalBool(br.cond, s.env);
        } catch {
          s.pending = { t: "ask", cond: br.cond, label: f.label, line: br.line, node, branch: b };
          return true;
        }
      }
      if (ok) {
        f.i++;
        s.stack.push({ nodes: br.body, i: 0, label: f.label, kind: "block", call: false });
        return false;
      }
    }
    f.i++;
    return false;
  }

  /** Aplica la respuesta a la condición pendiente. Devuelve true si enseguida aparece otra condición sin calcular. */
  applyAnswer(s: State, yes: boolean | "skip"): boolean {
    const p = s.pending;
    if (p.t !== "ask") return false;
    const f = s.stack[s.stack.length - 1];
    // ignorar: se salta todo el if / while sin entrar a ninguna rama
    if (yes === "skip") {
      f.i++;
      return false;
    }
    if (p.node.t === "while") {
      if (yes) s.stack.push({ nodes: p.node.body, i: 0, label: f.label, kind: "block", call: false });
      else f.i++;
    } else if (p.node.t === "if") {
      if (yes) {
        f.i++;
        s.stack.push({ nodes: p.node.branches[p.branch].body, i: 0, label: f.label, kind: "block", call: false });
      } else if (this.branch(s, f, p.node, p.branch + 1)) return true;
    }
    return false;
  }

  /** El usuario contestó si una condición se cumple. `all`: contestar igual todas las que falten. */
  answer(s: State, yes: boolean | "skip", all = false): State {
    if (s.pending.t !== "ask") return s;
    if (all) this.auto = yes;
    if (this.applyAnswer(s, yes)) {
      if (this.auto === null) return s;
      while (this.applyAnswer(s, this.auto));
    }
    return this.run(s);
  }

  choose(s: State, c: BodyChoice): State {
    const label = this.here(s) ?? "";
    s.log = [...s.log, { who: "▸", text: stripTags(c.text) }];
    s.stack.push({ nodes: c.body, i: 0, label, kind: "block", call: false });
    return this.run(s);
  }

  goto(s: State, target: string, call: boolean): State {
    const ok = call ? this.enterLabel(s, target, true) : this.jump(s, target);
    if (!ok) this.missing(s, target, this.here(s) ?? "");
    else this.run(s);
    return s;
  }

  /** scene / show / hide sobre las capas. */
  visual(s: State, node: BodyNode) {
    if (node.t === "scene") {
      // `scene … onlayer x` solo limpia esa capa
      const L = node.layer ?? "master";
      const rest = s.layers.shows.filter((x) => layerOf(x) !== L);
      if (L === "master") {
        s.layers = { scene: node.image === "black" || !node.image ? null : node.image, sceneAt: node.at, shows: rest };
        s.inferred = null; // ya hay un fondo propio
      }
      else s.layers = { ...s.layers, shows: node.image ? [...rest, [`scene:${L}`, node.image, node.at ? `at:${node.at}` : undefined, L]] : rest };
    } else if (node.t === "show") {
      this.show(s, node.image, node.at ? `at:${node.at}` : undefined, node.layer ?? undefined, node.tag ?? undefined, node.zorder ?? undefined);
    } else if (node.t === "hide") {
      const tag = node.tag ?? node.image.split(/\s+/)[0];
      const L = node.layer ?? "master";
      s.layers = { ...s.layers, shows: s.layers.shows.filter((x) => !(x[0] === tag && layerOf(x) === L)) };
    }
  }

  /** Idioma frecuente: `$ pos = show_character_at_pos(apos, last, "angel neutraldoll")`. */
  posShow(s: State, code: string) {
    const sc = /show_character_at_pos\(\s*([^,]+),[^,]+,\s*["']([^"']+)["']/.exec(code);
    if (!sc) return;
    let pos: string | undefined;
    try {
      const v = evaluate(sc[1], s.env);
      if (typeof v === "string") pos = v;
    } catch {
      /* sin posición */
    }
    this.show(s, sc[2], pos);
  }

  /**
   * Pantalla con la que se llega a `target` desde otra label: se reproducen en silencio los scene/show/hide
   * de las labels anteriores (siguiendo los saltos hacia atrás) hasta el salto que lleva a `target`.
   * Devuelve las capas y la label de donde salió el fondo, o null si no se encontró ninguno.
   */
  inferStage(target: string, env: Env, preds: Map<string, string[]>): { layers: Layers; from: string } | null {
    const seen = new Set<string>([target]);
    const go = (t: string, depth: number): { s: State; from: string } | null => {
      if (depth > 40) return null;
      for (const p of preds.get(t) ?? []) {
        if (seen.has(p)) continue;
        seen.add(p);
        const l = this.labels.get(p);
        if (!l) continue;
        const own = this.scratch(env);
        this.replay(own, l.body, t, 0);
        if (own.layers.scene) return { s: own, from: p };
        // sin fondo propio: lo que venía de antes + lo de esta label encima
        const before = go(p, depth + 1);
        if (before) {
          this.replay(before.s, l.body, t, 0);
          return { s: before.s, from: before.from };
        }
      }
      return null;
    };
    const r = go(target, 0);
    return r && (r.s.layers.scene || r.s.layers.shows.length) ? { layers: r.s.layers, from: r.from } : null;
  }

  /**
   * Cuando los saltos hacia atrás no dan ningún fondo (labels a las que se llega con `jump expression` o desde un
   * menú del mapa), se usa el último fondo que pone una label anterior del mismo archivo; y si no hay, el de la
   * siguiente. En estos juegos las labels de un mismo archivo comparten el escenario.
   */
  inferFromFile(target: string, env: Env): { layers: Layers; from: string } | null {
    const t = this.labels.get(target);
    if (!t) return null;
    const same = [...this.labels.values()].filter((l) => l.file === t.file && l.name !== target).sort((a, b) => a.line - b.line);
    const before = same.filter((l) => l.line < t.line).reverse();
    const after = same.filter((l) => l.line > t.line);
    for (const l of [...before, ...after]) {
      const own = this.scratch(env);
      this.replay(own, l.body, "", 0);
      // solo el fondo (un `scene`, o un `show bg …` que hace de fondo): los personajes de otra label no tienen por qué estar acá
      const bgs = own.layers.shows.filter((x) => /^bg\s/i.test(x[1]));
      if (own.layers.scene || bgs.length) return { layers: { scene: own.layers.scene, sceneAt: own.layers.sceneAt, shows: bgs }, from: l.name };
    }
    return null;
  }

  private scratch(env: Env): State {
    return { env: structuredClone(env), stack: [], layers: { scene: null, shows: [] }, music: null, pending: { t: "end", reason: "", label: null }, log: [] };
  }

  /** Aplica lo visual de un bloque. true = llegó al salto hacia `target` (o salió de la label) y hay que parar. */
  private replay(s: State, nodes: BodyNode[], target: string, depth: number): boolean {
    for (const n of nodes) {
      switch (n.t) {
        case "scene":
        case "show":
        case "hide":
          this.visual(s, n);
          break;
        case "say": {
          const ch = !n.who || n.who === "narrator" ? null : this.charName(n.who);
          if (ch?.image && n.attrs?.length) this.show(s, `${ch.image} ${n.attrs.join(" ")}`);
          break;
        }
        case "python":
          try {
            execPython(n.code, s.env);
          } catch {
            /* sigue */
          }
          this.posShow(s, n.code);
          if (new RegExp(`renpy\\.(jump|call)\\(\\s*["']${target}["']`).test(n.code)) return true;
          break;
        case "if": {
          // la rama que lleva a target, o la primera que se cumple
          const br = n.branches.find((b) => reaches(b.body, target)) ??
            n.branches.find((b) => { try { return b.cond == null || evalBool(b.cond, s.env) === true; } catch { return false; } });
          if (br && this.replay(s, br.body, target, depth)) return true;
          break;
        }
        case "menu": {
          const c = n.choices.find((x) => reaches(x.body, target));
          if (c && this.replay(s, c.body, target, depth)) return true;
          break;
        }
        case "jump":
        case "call":
          if (n.target === target) return true;
          if (n.t === "jump") return true; // se va a otra parte: lo que siga no corre
          // subrutinas cortas que solo muestran sprites (`call olivesad`)
          if (depth < 3) {
            const sub = this.labels.get(n.target);
            if (sub && sub.words === 0 && sub.menus === 0) this.replay(s, sub.body, target, depth + 1);
          }
          break;
        case "return":
          if (depth > 0) return false;
          return true;
      }
    }
    return false;
  }

  show(s: State, image: string, pos?: string, layer?: string, tagAs?: string, z?: number) {
    const tag = tagAs ?? image.split(/\s+/)[0];
    const L = layer ?? "master";
    const same = (x: Shown) => x[0] === tag && layerOf(x) === L;
    const prev = s.layers.shows.find(same);
    const shows = s.layers.shows.filter((x) => !same(x));
    // si ya estaba, queda en su lugar (Ren'Py no lo pasa adelante)
    const entry: Shown = [tag, image, pos ?? prev?.[2], layer, z ?? prev?.[4]];
    const at = prev ? s.layers.shows.indexOf(prev) : -1;
    if (at >= 0) shows.splice(at, 0, entry);
    else shows.push(entry);
    s.layers = { ...s.layers, shows };
  }

  missing(s: State, target: string, label: string): boolean {
    s.pending = { t: "end", reason: `Salta a ${target}, que no existe en el guion.`, label };
    return true;
  }
}

export default function Player({ start }: { start: string | null }) {
  const ctx = useAnalysis();
  const { data, labels, chars } = ctx;
  const [entry, setEntry] = useState(start ?? data.game.entry ?? "start");
  const [state, setState] = useState<State | null>(null);
  const [history, setHistory] = useState<State[]>([]);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastId = useRef(0);
  const muteKey = `rmview.mute.${data.game.name ?? ""}`;
  const [muted, setMuted] = useState<Set<string>>(() => new Set(JSON.parse(localStorage.getItem(muteKey) ?? "[]")));
  const [toastsOn, setToastsOn] = useState(() => localStorage.getItem("rmview.toasts") !== "off");
  const watch = useMemo(
    () =>
      new Set(
        data.variables
          .filter((v) => v.kind !== "define" && !v.name.startsWith("_") && !v.name.startsWith("config."))
          // las "decorativas" (quién habla, sudor, posición anterior…) cambian casi en cada línea y nunca se leen en el guion
          .filter((v) => !(v.reads.length === 0 && v.writes.length >= 5) && v.writes.length < 100)
          .map((v) => v.name),
      ),
    [data.variables],
  );

  function mute(name: string) {
    const next = new Set(muted).add(name);
    setMuted(next);
    localStorage.setItem(muteKey, JSON.stringify([...next]));
    setToasts((ts) => ts.filter((t) => t.name !== name));
  }

  function notify(changes: [string, Py | undefined, Py | undefined][]) {
    changes = changes.filter(([n]) => !muted.has(n));
    if (!toastsOn || !changes.length) return;
    setToasts((ts) => {
      let next = [...ts];
      for (const [name, from, to] of changes) {
        const old = next.find((t) => t.name === name);
        next = next.filter((t) => t.name !== name);
        // si ya había un aviso de esta variable, se junta: "de" queda el valor original
        const first = old ? old.from : from;
        if (!sameVal(first, to)) next.push({ id: ++toastId.current, name, from: first, to });
      }
      return next.slice(-6);
    });
  }
  useEffect(() => {
    if (!toasts.length) return;
    const t = setTimeout(() => setToasts((ts) => ts.slice(1)), 4000);
    return () => clearTimeout(t);
  }, [toasts]);

  useEffect(() => {
    setEntry(start ?? data.game.entry ?? "start");
    setState(null);
    setToasts([]);
  }, [start, data.game.entry]);

  const machine = useMemo(() => {
    // siguiente label del mismo archivo, para cuando una label se termina sin jump/return
    const byFile = new Map<string, Label[]>();
    for (const l of data.labels) {
      if (!byFile.has(l.file)) byFile.set(l.file, []);
      byFile.get(l.file)!.push(l);
    }
    const next = new Map<string, string | null>();
    for (const ls of byFile.values()) {
      ls.sort((a, b) => a.line - b.line);
      ls.forEach((l, i) => next.set(l.name, ls[i + 1]?.name ?? null));
    }
    return new Machine(labels, next, (id) => {
      const c = chars.get(id);
      return { name: c?.name ?? null, color: c?.color ?? null, image: c?.image ?? null };
    });
  }, [data.labels, labels, chars]);

  // label → labels que llegan a ella (jump, call, menú, fallthrough), para armar la pantalla al empezar
  const preds = useMemo(() => {
    const owner = new Map(data.graph.nodes.map((n) => [n.id, n.label]));
    const out = new Map<string, string[]>();
    for (const e of data.graph.edges) {
      if (!["jump", "call", "fallthrough", "menu", "screen"].includes(e.type)) continue;
      const from = owner.get(e.source);
      const to = owner.get(e.target) ?? e.target;
      if (!from || from === to) continue;
      if (!out.has(to)) out.set(to, []);
      if (!out.get(to)!.includes(from)) out.get(to)!.push(from);
    }
    return out;
  }, [data.graph]);

  function begin(env: Env) {
    const s: State = {
      env,
      stack: [],
      layers: { scene: null, shows: [] },
      music: null,
      pending: { t: "end", reason: "", label: null },
      log: [],
    };
    if (!machine.enterLabel(s, entry, false)) return;
    // empezar a mitad de capítulo: si la label no pone su propio fondo, se arma con lo que dejaron las anteriores
    const l = labels.get(entry);
    if (l && !setsScene(l.body)) {
      const inf = machine.inferStage(entry, env, preds) ?? machine.inferFromFile(entry, env);
      if (inf) {
        s.layers = inf.layers;
        s.inferred = inf.from;
      }
    }
    setHistory([]);
    machine.auto = null;
    setState(machine.run(s));
  }

  function act(fn: (s: State) => State, silent = false) {
    if (!state) return;
    setHistory((h) => [...h.slice(-200), state]);
    const next = fn(clone(state));
    if (!silent) notify(diffEnv(state.env, next.env, watch));
    setState(next);
  }

  if (!state) return <Setup entry={entry} setEntry={setEntry} onStart={begin} />;
  return (
    <Stage
      state={state}
      canBack={history.length > 0}
      onBack={() => {
        setState(history[history.length - 1]);
        setHistory((h) => h.slice(0, -1));
      }}
      onNext={() => act((s) => machine.run(s))}
      onChoose={(c) => act((s) => machine.choose(s, c))}
      onAnswer={(yes, all) => act((s) => machine.answer(s, yes, all))}
      onGoto={(t, call) => act((s) => machine.goto(s, t, call))}
      onSetVar={(k, v) =>
        act((s) => {
          if (v === undefined) delete s.env[k];
          else s.env[k] = v;
          s.pending = { ...s.pending };
          return s;
        }, true)
      }
      toasts={toasts}
      onDismiss={(id) => setToasts((ts) => ts.filter((t) => t.id !== id))}
      onMute={mute}
      toastsOn={toastsOn}
      onToggleToasts={() => {
        localStorage.setItem("rmview.toasts", toastsOn ? "off" : "on");
        setToastsOn(!toastsOn);
        setToasts([]);
      }}
      mutedCount={muted.size}
      onUnmuteAll={() => {
        setMuted(new Set());
        localStorage.removeItem(muteKey);
      }}
      onRestart={() => {
        setState(null);
        setToasts([]);
      }}
    />
  );
}

// ---- configuración ----------------------------------------------------------

function Setup({ entry, setEntry, onStart }: { entry: string; setEntry: (s: string) => void; onStart: (env: Env) => void }) {
  const { data, labels, link } = useAnalysis();
  // solo las variables que el guion consulta en algún lado
  const vars = useMemo(
    () => data.variables.filter((v) => v.kind !== "define" && (v.reads.length > 0 || v.kind === "persistent")).sort((a, b) => b.reads.length - a.reads.length),
    [data.variables],
  );
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(vars.map((v) => [v.name, v.default ?? ""])),
  );
  const [q, setQ] = useState("");
  const ok = labels.has(entry);
  const shown = vars.filter((v) => !q || v.name.toLowerCase().includes(q.toLowerCase()));

  function start() {
    const env: Env = {};
    // las constantes (define) también, para poder evaluar condiciones que las usan
    for (const v of data.variables) {
      // también los `default` que no están en la lista (solo los usan las imágenes armadas: `bfx == None`)
      if (v.kind === "define" || (v.kind === "default" && !(v.name in values))) {
        const d = parseDefault(v.default);
        if (d !== undefined) env[v.name] = d;
      }
    }
    for (const [k, txt] of Object.entries(values)) {
      const d = parseDefault(txt.trim() || null);
      if (d !== undefined) env[k] = d;
    }
    // los transforms (`offscreen`, `leftpos`…) son objetos en Ren'Py: se comparan como valores únicos
    for (const t of [...Object.keys(BUILTIN_AT), ...Object.keys(data.assets.sprites?.transforms ?? {})]) {
      if (!(t in env)) env[t] = `<transform ${t}>`;
    }
    // valores que dependen de otras variables (`default mplaying = mtitle`): se resuelven en varias pasadas
    const pending: [string, string][] = [
      ...data.variables.filter((v) => (v.kind === "define" || (v.kind === "default" && !(v.name in values))) && v.default && !(v.name in env)).map((v) => [v.name, v.default!] as [string, string]),
      ...Object.entries(values).filter(([k, t]) => t.trim() && !(k in env)),
    ];
    for (let pass = 0; pass < 4 && pending.length; pass++) {
      for (let i = pending.length - 1; i >= 0; i--) {
        try {
          env[pending[i][0]] = evaluate(pending[i][1], env);
          pending.splice(i, 1);
        } catch {
          /* todavía no se puede */
        }
      }
    }
    onStart(env);
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>{tr("Jugar")}</h1>
        <p className="muted">
          {tr("Corre el guion acá mismo desde la label que elijas, con las imágenes del juego. Los diálogos, menús y saltos se siguen solos; si aparece una condición que no se puede calcular, te pregunta.")}
        </p>
      </header>
      <section className="card">
        <h2>{tr("Desde dónde")}</h2>
        <div className="p-row">
          <input list="player-labels" value={entry} onChange={(e) => setEntry(e.target.value.trim())} placeholder={tr("nombre de label")} />
          <datalist id="player-labels">
            {data.labels.slice(0, 3000).map((l) => (
              <option key={l.name} value={l.name} />
            ))}
          </datalist>
          <button className="btn primary" disabled={!ok} onClick={start}>
            ▶ {tr("Empezar")}
          </button>
          {ok ? (
            <a className="muted small" href={link("guion", entry)}>
              {labels.get(entry)!.file}:{labels.get(entry)!.line}
            </a>
          ) : (
            <span className="small warn-text">{tr("No hay ninguna label con ese nombre.")}</span>
          )}
        </div>
        <p className="muted small">{tr("Tip: en el Mapa, seleccioná un nodo y tocá “▶ Jugar desde acá”.")}</p>
      </section>
      <section className="card">
        <h2>{tr("Variables al empezar")} ({vars.length})</h2>
        <p className="muted small">
          {tr("Valores en sintaxis de Python")} (<code>True</code>, <code>3</code>, <code>"texto"</code>).{" "}
          {tr("Arrancan con el valor por defecto del juego; cambialos para simular que antes elegiste otra cosa. Si dejás uno vacío, queda como desconocido y te pregunta cada condición que lo use.")}
        </p>
        {vars.length > 12 && <input className="var-filter" placeholder={tr("filtrar…")} value={q} onChange={(e) => setQ(e.target.value)} />}
        <div className="var-grid">
          {shown.slice(0, 400).map((v) => {
            const txt = values[v.name] ?? "";
            const bad = txt.trim() !== "" && parseDefault(txt) === undefined;
            return (
              <label key={v.name} className="var-cell" title={tr("{r} lecturas · {w} escrituras", { r: v.reads.length, w: v.writes.length })}>
                <code>{v.name}</code>
                <input className={bad ? "bad" : ""} value={txt} onChange={(e) => setValues({ ...values, [v.name]: e.target.value })} />
              </label>
            );
          })}
        </div>
        {shown.length > 400 && <p className="muted small">{tr("Mostrando 400 de {n}: usá el filtro.", { n: shown.length })}</p>}
      </section>
    </div>
  );
}

// ---- escenario --------------------------------------------------------------

function Stage(props: {
  state: State;
  canBack: boolean;
  onBack: () => void;
  onNext: () => void;
  onChoose: (c: BodyChoice) => void;
  onAnswer: (yes: boolean | "skip", all?: boolean) => void;
  onGoto: (target: string, call: boolean) => void;
  onSetVar: (k: string, v: Py | undefined) => void;
  onRestart: () => void;
  toasts: Toast[];
  onDismiss: (id: number) => void;
  onMute: (name: string) => void;
  toastsOn: boolean;
  onToggleToasts: () => void;
  mutedCount: number;
  onUnmuteAll: () => void;
}) {
  const { state, onNext } = props;
  const ctx = useAnalysis();
  const p = state.pending;
  const [sound, setSound] = useState(true);
  const [showHidden, setShowHidden] = useState(false);
  const [panel, setPanel] = useState<"vars" | "items" | "log" | null>(null);
  const audioRef = useRef<HTMLAudioElement>(null);

  const [W, H] = ctx.data.assets.sprites?.screen ?? [1280, 720];
  const stageRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 1280, h: 720 });
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setBox({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const k = Math.min(box.w / W, box.h / H) || 1;
  // RPG Maker: el mapa donde está pasando (las labels son mapNNN / mapNNN_evE_pK; en eventos comunes
  // y batallas se queda el último mapa) y el evento que está corriendo, para centrar la vista
  const isRM = ctx.data.game.engine === "rpgmaker";
  const curLabel = "label" in p ? p.label : null;
  const lastMap = useRef<{ map: number; ev: number | null } | null>(null);
  const mm = curLabel ? /^map(\d+)(?:_ev(\d+))?/.exec(curLabel) : null;
  if (mm) lastMap.current = { map: Number(mm[1]), ev: mm[2] ? Number(mm[2]) : null };
  const rmPlace = isRM ? lastMap.current : null;
  // el menú de una room o de un mapa se elige tocándolo (si las opciones traen dónde están)
  const gmSprites = useMemo(() => new Map((ctx.data.gamemaker?.sprites ?? []).map((x) => [x.name, x])), [ctx.data]);
  const gmMemory = useRef<MapMemory>(new Map()); // dónde quedó la cámara en cada escena
  const mapChoices: Opt[] = p.t === "menu" && p.map && p.choices.length > 0 && p.choices.every((x) => x.c.ref) ? p.choices : NO_CHOICES;
  const ref = mapChoices[0]?.c.ref;
  const [asList, setAsList] = useState(() => localStorage.getItem("mapAsList") === "1");
  const showAsList = (v: boolean) => {
    localStorage.setItem("mapAsList", v ? "1" : "0");
    setAsList(v);
  };
  const gm = useGmScene(ctx.aid, ctx.data.game.engine === "gamemaker" ? ref?.room ?? null : null, gmSprites, ctx.assetUrl);
  const rm = useRmScene(ctx.aid, ctx.data.game.engine === "rpgmaker" ? ref?.mapId ?? null : null, state.env, ctx.assetUrl);
  const stage = gm.scene ?? rm.scene;
  const onMap = !!ref && !gm.error && !rm.error && (ctx.data.game.engine === "gamemaker" || ref.mapId !== undefined);
  const musicFile = state.music ? ctx.audioFile(state.music) : null;
  const musicUrl = musicFile ? ctx.assetUrl(musicFile) : null;

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.key === " " || e.key === "Enter") && p.t === "say" && !(e.target instanceof HTMLInputElement)) {
        e.preventDefault();
        onNext();
      }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [p, onNext]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = 0.4;
  }, [musicUrl]);

  return (
    <div className="player">
      <div className="player-bar">
        <button className="btn ghost" onClick={props.onRestart}>
          ← {tr("Configurar")}
        </button>
        <button className="btn ghost" disabled={!props.canBack} onClick={props.onBack}>
          ↶ {tr("Atrás")}
        </button>
        <span className="muted small">
          {"label" in p && p.label && (
            <a href={ctx.link("guion", "line" in p ? `${p.label}:${p.line}` : p.label)}>
              {p.label}
              {"line" in p ? `:${p.line}` : ""}
            </a>
          )}
        </span>
        {state.inferred && (
          <span className="tag" title={tr("Empezaste a mitad de capítulo: el fondo y los personajes se armaron con lo que mostraba la label anterior")}>
            {tr("pantalla tomada de")} <a href={ctx.link("guion", state.inferred)}>{state.inferred}</a>
          </span>
        )}
        <span className="right" />
        <button
          className={`btn ghost ${props.toastsOn ? "on" : ""}`}
          title={props.toastsOn ? tr("Avisar cuando cambia una variable (click para apagar)") : tr("Los avisos de variables están apagados")}
          onClick={props.onToggleToasts}
        >
          🔔 {tr("Notificaciones")}
        </button>
        {props.mutedCount > 0 && (
          <button className="btn ghost small" title={tr("Volver a avisar de las variables silenciadas")} onClick={props.onUnmuteAll}>
            {tr("{n} silenciadas", { n: props.mutedCount })} ✕
          </button>
        )}
        <button className={`btn ghost ${panel === "vars" ? "on" : ""}`} onClick={() => setPanel(panel === "vars" ? null : "vars")}>
          𝑥 {tr("Variables")}
        </button>
        {ctx.data.inventory && (
          <button className={`btn ghost ${panel === "items" ? "on" : ""}`} onClick={() => setPanel(panel === "items" ? null : "items")}>
            🎒 {tr("Items")}
          </button>
        )}
        <button className={`btn ghost ${panel === "log" ? "on" : ""}`} onClick={() => setPanel(panel === "log" ? null : "log")}>
          ☰ {tr("Historial")}
        </button>
        {musicUrl && (
          <button className="btn ghost" onClick={() => setSound(!sound)} title={musicFile!}>
            {sound ? "🔊" : "🔇"}
          </button>
        )}
      </div>
      <div className="player-main">
        <div ref={stageRef} className={`stage ${p.t === "say" ? "clickable" : ""}`} onClick={() => p.t === "say" && onNext()}>
          <Toasts items={props.toasts} onDismiss={props.onDismiss} onMute={props.onMute} />
          <div className="stage-canvas" ref={canvasRef} style={{ width: W, height: H, transform: `scale(${k})`, left: (box.w - W * k) / 2, top: (box.h - H * k) / 2 }}>
            {rmPlace && (
              <RMMapView aid={ctx.aid} mapId={rmPlace.map} focus={rmPlace.ev} env={state.env} W={W} H={H} assetUrl={ctx.assetUrl} />
            )}
            {orderLayers(state.layers.shows).filter((x) => (x[4] ?? 0) < 0 && layerOf(x) === "master").map(([tag, image, pos, layer]) => (
              <Placed key={`${layer ?? ""}/${tag}`} image={image} at={pos ? (pos.startsWith("at:") ? pos.slice(3) : `pos:${pos}`) : null} env={state.env} W={W} H={H} />
            ))}
            {state.layers.scene && !(rmPlace && state.layers.scene.startsWith("parallax ")) && (
              <Placed image={state.layers.scene} at={state.layers.sceneAt} env={state.env} W={W} H={H} />
            )}
            {orderLayers(state.layers.shows).filter((x) => (x[4] ?? 0) >= 0 || layerOf(x) !== "master").map(([tag, image, pos, layer]) => (
              <Placed key={`${layer ?? ""}/${tag}`} image={image} at={pos ? (pos.startsWith("at:") ? pos.slice(3) : `pos:${pos}`) : null} env={state.env} W={W} H={H} />
            ))}
          </div>

          {p.t === "say" && (
            <div className={`textbox ${p.face ? "has-face" : ""}`}>
              {p.face && <Face face={p.face} url={ctx.assetUrl} />}
              {p.who && (
                <div className="who" style={{ color: p.color ?? undefined }}>
                  {p.who}
                </div>
              )}
              <div className="what">{p.text}</div>
              <div className="ctc">▼</div>
            </div>
          )}

          {p.t === "menu" && onMap && !asList && (stage
            ? <MapStage key={stage.key} scene={stage} choices={p.choices} box={box} memory={gmMemory.current} onChoose={props.onChoose} onList={() => showAsList(true)} />
            : <div className="center-msg"><div className="spinner" /></div>)}

          {p.t === "menu" && (!onMap || asList) && (
            <div className="overlay" onClick={(e) => e.stopPropagation()}>
              {p.caption && (
                <div className={`textbox static ${p.capFace ? "has-face" : ""}`}>
                  {p.capFace && <Face face={p.capFace} url={ctx.assetUrl} />}
                  {p.capWho && <div className="who" style={{ color: p.capColor ?? undefined }}>{p.capWho}</div>}
                  <div className="what">{p.caption}</div>
                </div>
              )}
              <div className="choices">
                {onMap && (
                  <button className="link small" onClick={() => showAsList(false)}>🗺 {tr("Elegir en el mapa")}</button>
                )}
                {p.choices
                  .filter((x) => x.ok !== false || showHidden)
                  .map(({ c, ok }) => (
                    <button key={c.id} className={`choice-btn ${ok === false ? "off" : ""}`} onClick={() => props.onChoose(c)}>
                      {stripTags(interpolate(c.text, state.env))}
                      {ok === null && <span className="tag" title={tr("No se sabe si {c}", { c: c.cond ?? "" })}>¿{c.cond}?</span>}
                      {ok === false && <span className="tag">{tr("oculta:")} {c.cond}</span>}
                    </button>
                  ))}
                {p.choices.some((x) => x.ok === false) && (
                  <button className="link small" onClick={() => setShowHidden(!showHidden)}>
                    {showHidden ? tr("Esconder opciones bloqueadas") : tr("Ver {n} opción(es) bloqueada(s)", { n: p.choices.filter((x) => x.ok === false).length })}
                  </button>
                )}
              </div>
            </div>
          )}

          {p.t === "ask" && (
            <div className="overlay">
              <div className="ask-card">
                <p>{tr("No sé calcular esta condición:")}</p>
                <code className="cond">{p.cond}</code>
                <p className="muted small">{tr("¿Se cumple?")}</p>
                <p className="muted small">{tr("Con Ctrl + clic, todas las que falten se contestan igual (Sí, No o Ignorar).")}</p>
                <div className="p-row center">
                  <button className="btn primary" onClick={(e) => props.onAnswer(true, e.ctrlKey || e.metaKey)}>
                    {tr("Sí")}
                  </button>
                  <button className="btn" onClick={(e) => props.onAnswer(false, e.ctrlKey || e.metaKey)}>
                    {tr("No")}
                  </button>
                  <button className="btn ghost" title={tr("Salta todo el bloque, sin entrar a ninguna rama.")} onClick={(e) => props.onAnswer("skip", e.ctrlKey || e.metaKey)}>
                    {tr("Ignorar condición")}
                  </button>
                </div>
              </div>
            </div>
          )}

          {(p.t === "jump" || p.t === "screen") && <GotoCard p={p} onGoto={props.onGoto} onNext={onNext} />}

          {p.t === "end" && (
            <div className="overlay">
              <div className="ask-card">
                <h2>🏁 {tr("Fin")}</h2>
                <p>{p.reason}</p>
                <div className="p-row center">
                  <button className="btn primary" onClick={props.onRestart}>
                    {tr("Volver a empezar")}
                  </button>
                  {props.canBack && (
                    <button className="btn" onClick={props.onBack}>
                      ↶ {tr("Atrás")}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
        {panel === "vars" && <VarsPanel env={state.env} onSet={props.onSetVar} />}
        {panel === "items" && ctx.data.inventory && <ItemsPanel inv={ctx.data.inventory} env={state.env} onSet={props.onSetVar} />}
        {panel === "log" && (
          <aside className="player-side log">
            {state.log.length === 0 && <p className="muted small">{tr("Todavía nada.")}</p>}
            {state.log.slice(-200).map((l, i) => (
              <p key={i}>
                {l.who && <b>{l.who}: </b>}
                {l.text}
              </p>
            ))}
          </aside>
        )}
      </div>
      {musicUrl && sound && <audio ref={audioRef} src={musicUrl} autoPlay loop />}
    </div>
  );
}

function GotoCard({
  p,
  onGoto,
  onNext,
}: {
  p: Extract<Pending, { t: "jump" } | { t: "screen" }>;
  onGoto: (target: string, call: boolean) => void;
  onNext: () => void;
}) {
  const { data, labels } = useAnalysis();
  const [t, setT] = useState(p.t === "jump" ? p.guess ?? "" : "");
  return (
    <div className="overlay">
      <div className="ask-card">
        {p.t === "jump" ? (
          <>
            <p>{tr("Salto dinámico: el destino se calcula en el juego.")}</p>
            <code className="cond">{p.expr}</code>
          </>
        ) : (
          <>
            <p>
              {tr("Acá el juego muestra la pantalla")} <code>{p.screen}</code> {tr("(un menú propio, mapa, etc.).")}
            </p>
            <p className="muted small">{tr("Podés seguir de largo o elegir a qué label te llevaría.")}</p>
          </>
        )}
        <div className="p-row center">
          <input list="goto-labels" value={t} onChange={(e) => setT(e.target.value.trim())} placeholder={tr("label destino")} />
          <datalist id="goto-labels">
            {data.labels.slice(0, 3000).map((l) => (
              <option key={l.name} value={l.name} />
            ))}
          </datalist>
          <button className="btn primary" disabled={!labels.has(t)} onClick={() => onGoto(t, p.t === "jump" && p.call)}>
            {tr("Ir")}
          </button>
          {p.t === "screen" && (
            <button className="btn" onClick={onNext}>
              {tr("Seguir de largo")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** Rostro de RPG Maker: imagen suelta (XP) o uno de los 8 de una hoja de 4×2 (MV/MZ, "archivo#índice"). */
function Face({ face, url }: { face: string; url: (p: string) => string | null }) {
  const [file, idx] = face.split("#");
  const src = url(file);
  if (!src) return null;
  if (idx === undefined) return <img className="face" src={src} alt="" />;
  const i = Number(idx) || 0;
  return (
    <div
      className="face"
      style={{ backgroundImage: `url("${src}")`, backgroundSize: "400% 200%", backgroundPosition: `${((i % 4) / 3) * 100}% ${Math.floor(i / 4) * 100}%` }}
    />
  );
}

function Toasts({ items, onDismiss, onMute }: { items: Toast[]; onDismiss: (id: number) => void; onMute: (name: string) => void }) {
  if (!items.length) return null;
  const show = (v: Py | undefined) => {
    if (v === undefined) return "?";
    const r = repr(v);
    return r.length > 40 ? r.slice(0, 39) + "…" : r;
  };
  return (
    <div className="toasts">
      {items.map((t) => {
        const num = typeof t.from === "number" && typeof t.to === "number";
        const d = num ? (t.to as number) - (t.from as number) : 0;
        const dir = num ? (d > 0 ? "up" : "down") : t.to === true ? "up" : t.to === false ? "down" : "";
        return (
          <div
            key={t.id}
            className={`toast ${dir}`}
            title={tr("Click para cerrar")}
            onClick={(e) => {
              e.stopPropagation();
              onDismiss(t.id);
            }}
          >
            <code>{t.name}</code>
            {t.from === undefined ? (
              <span>
                = <b>{show(t.to)}</b>
              </span>
            ) : num ? (
              <span>
                <b>{d > 0 ? `+${+d.toFixed(4)}` : +d.toFixed(4)}</b> <span className="muted">→ {show(t.to)}</span>
              </span>
            ) : (
              <span>
                <span className="muted">{show(t.from)} →</span> <b>{show(t.to)}</b>
              </span>
            )}
            <button
              className="toast-mute"
              title={tr("No avisar más de {n}", { n: t.name })}
              onClick={(e) => {
                e.stopPropagation();
                onMute(t.name);
              }}
            >
              {tr("silenciar")}
            </button>
          </div>
        );
      })}
    </div>
  );
}

/** Inventario de RPG Maker: cantidad de cada ítem, arma y armadura, y el oro. Cambiarlos cambia la variable que usa el guion. */
function ItemsPanel({ inv, env, onSet }: { inv: Inventory; env: Env; onSet: (k: string, v: Py | undefined) => void }) {
  const [tab, setTab] = useState<"items" | "weapons" | "armors">("items");
  const [q, setQ] = useState("");
  const [onlyHave, setOnlyHave] = useState(false);
  const qty = (k: string) => (typeof env[k] === "number" ? (env[k] as number) : 0);
  const rows = inv[tab].filter((r) => (!q || r.name.toLowerCase().includes(q.toLowerCase())) && (!onlyHave || qty(r.var) > 0));
  const gold = inv.gold.var;
  const set = (k: string, n: number) => onSet(k, Math.max(0, Math.round(n || 0)));
  const label = { items: tr("Ítems"), weapons: tr("Armas"), armors: tr("Armaduras") };
  return (
    <aside className="player-side items-panel">
      <label className="var-cell gold">
        <code>💰 {inv.gold.currency ?? tr("Oro")}</code>
        <input key={qty(gold)} type="number" min={0} defaultValue={qty(gold)} onBlur={(e) => set(gold, Number(e.target.value))} />
      </label>
      <div className="items-tabs">
        {(["items", "weapons", "armors"] as const).map((t) => (
          <button key={t} className={`btn ghost small ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>
            {label[t]} ({inv[t].filter((r) => qty(r.var) > 0).length}/{inv[t].length})
          </button>
        ))}
      </div>
      <input className="items-search" placeholder={tr("Buscar…")} value={q} onChange={(e) => setQ(e.target.value)} />
      <label className="small muted">
        <input type="checkbox" checked={onlyHave} onChange={(e) => setOnlyHave(e.target.checked)} /> {tr("Solo los que tengo")}
      </label>
      {rows.map((r) => (
        <div key={r.var} className="item-row">
          <span className="item-name" title={r.var}>{r.key ? "🔑 " : ""}{r.name}</span>
          <button className="btn ghost small" onClick={() => set(r.var, qty(r.var) - 1)}>−</button>
          <input key={qty(r.var)} type="number" min={0} defaultValue={qty(r.var)} onBlur={(e) => set(r.var, Number(e.target.value))} />
          <button className="btn ghost small" onClick={() => set(r.var, qty(r.var) + 1)}>+</button>
        </div>
      ))}
      {!rows.length && <p className="muted small">{tr("Nada que mostrar.")}</p>}
    </aside>
  );
}

function VarsPanel({ env, onSet }: { env: Env; onSet: (k: string, v: Py | undefined) => void }) {
  const { data } = useAnalysis();
  const names = useMemo(() => {
    const read = new Set(data.variables.filter((v) => v.reads.length && v.kind !== "define").map((v) => v.name));
    return [...new Set([...Object.keys(env).filter((k) => read.has(k)), ...read])].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  }, [env, data.variables]);
  return (
    <aside className="player-side">
      <p className="muted small">{tr("Valores actuales (podés cambiarlos). Vacío = desconocido.")}</p>
      {names.map((k) => (
        <label key={k} className="var-cell">
          <code>{k}</code>
          <input
            key={k in env ? repr(env[k]) : "?"}
            defaultValue={k in env ? repr(env[k]) : ""}
            placeholder="?"
            onBlur={(e) => {
              const txt = e.target.value.trim();
              const cur = k in env ? repr(env[k]) : "";
              if (txt === cur) return;
              onSet(k, txt ? parseDefault(txt) : undefined);
            }}
          />
        </label>
      ))}
    </aside>
  );
}


/** "master" primero y después las otras capas (inventory, overlay…) en el orden en que aparecieron. */
function orderLayers(shows: Shown[]): Shown[] {
  const names = ["master", ...new Set(shows.map(layerOf).filter((l) => l !== "master"))];
  // dentro de cada capa, `zorder` más alto va adelante (a igual zorder, el orden en que se mostraron)
  return names.flatMap((n) => shows.filter((x) => layerOf(x) === n).sort((a, b) => (a[4] ?? 0) - (b[4] ?? 0)));
}

/** ¿Este bloque salta o llama a `target` (en cualquier nivel)? */
function reaches(nodes: BodyNode[], target: string): boolean {
  return nodes.some((n) => {
    if ((n.t === "jump" || n.t === "call") && n.target === target) return true;
    if (n.t === "python" && n.code.includes(`"${target}"`)) return true;
    if (n.t === "if") return n.branches.some((b) => reaches(b.body, target));
    if (n.t === "menu") return n.choices.some((c) => reaches(c.body, target));
    if (n.t === "while") return reaches(n.body, target);
    return false;
  });
}

/** ¿La label pone su propio fondo antes de mostrar algo? */
function setsScene(nodes: BodyNode[]): boolean {
  for (const n of nodes) {
    if (n.t === "scene") return true;
    if (n.t === "say" || n.t === "menu" || n.t === "jump" || n.t === "call" || n.t === "if") return false;
  }
  return false;
}
