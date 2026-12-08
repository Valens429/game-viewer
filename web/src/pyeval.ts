// Evaluador mínimo de expresiones y asignaciones de Python, para el reproductor.
// No ejecuta código del juego: solo entiende literales, variables, operadores y unas
// pocas funciones puras. Si algo no se puede calcular, tira Unknown y el reproductor
// le pregunta al usuario.

export class Unknown extends Error {}

export type Py = number | string | boolean | null | Py[] | { [k: string]: Py };
export type Env = Record<string, Py>;

type Tok = { k: "num" | "str" | "name" | "op" | "end"; v: string };

const OPS = ["**", "//", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "(", ")", "[", "]", "{", "}", ",", ":", ".", "+", "-", "*", "/", "%", "<", ">", "="];

function lex(src: string): Tok[] {
  const out: Tok[] = [];
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (/\s/.test(c)) { i++; continue; }
    if (c === "#") break;
    if (/[0-9]/.test(c) || (c === "." && /[0-9]/.test(src[i + 1] ?? ""))) {
      const m = /^[0-9_]*\.?[0-9_]*(e[+-]?[0-9]+)?/i.exec(src.slice(i))!;
      out.push({ k: "num", v: m[0].replace(/_/g, "") });
      i += m[0].length;
      continue;
    }
    const sm = /^[rRuUbBfF]{0,2}("""|'''|"|')/.exec(src.slice(i));
    if (sm) {
      const pre = sm[0].slice(0, sm[0].length - sm[1].length).toLowerCase();
      if (pre.includes("f")) throw new Unknown("f-string");
      const q = sm[1];
      let j = i + sm[0].length, s = "";
      while (j < src.length && src.slice(j, j + q.length) !== q) {
        if (src[j] === "\\" && !pre.includes("r")) {
          const n = src[j + 1];
          s += n === "n" ? "\n" : n === "t" ? "\t" : n;
          j += 2;
        } else s += src[j++];
      }
      out.push({ k: "str", v: s });
      i = j + q.length;
      continue;
    }
    const nm = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i));
    if (nm) { out.push({ k: "name", v: nm[0] }); i += nm[0].length; continue; }
    const op = OPS.find((o) => src.startsWith(o, i));
    if (!op) throw new Unknown(`símbolo ${c}`);
    out.push({ k: "op", v: op });
    i += op.length;
  }
  out.push({ k: "end", v: "" });
  return out;
}

const truthy = (v: Py): boolean =>
  v === null ? false : Array.isArray(v) ? v.length > 0 : typeof v === "object" ? Object.keys(v).length > 0 : !!v;

function eq(a: Py, b: Py): boolean {
  if (Array.isArray(a) && Array.isArray(b)) {
    const bb = b;
    return a.length === bb.length && a.every((x, i) => eq(x, bb[i]));
  }
  if (typeof a === "boolean") a = +a;
  if (typeof b === "boolean") b = +b;
  return a === b;
}

function num(v: Py): number {
  if (typeof v === "number") return v;
  if (typeof v === "boolean") return +v;
  throw new Unknown("no es número");
}

const FUNCS: Record<string, (a: Py[]) => Py> = {
  // el reproductor hace de "PC" común (sin Steam Deck, móvil ni consola)
  "renpy.variant": ([x]) => ["pc", "large", "medium"].includes(String(x)),
  "renpy.mobile": () => false,
  len: ([x]) => (typeof x === "string" || Array.isArray(x) ? x.length : x && typeof x === "object" ? Object.keys(x).length : (() => { throw new Unknown("len"); })()),
  int: ([x]) => Math.trunc(typeof x === "string" ? parseFloat(x) : num(x)),
  float: ([x]) => (typeof x === "string" ? parseFloat(x) : num(x)),
  str: ([x]) => repr(x, true),
  bool: ([x]) => truthy(x),
  abs: ([x]) => Math.abs(num(x)),
  min: (a) => (a.length === 1 && Array.isArray(a[0]) ? a[0] : a).reduce((m, x) => (num(x) < num(m) ? x : m)),
  max: (a) => (a.length === 1 && Array.isArray(a[0]) ? a[0] : a).reduce((m, x) => (num(x) > num(m) ? x : m)),
};

export function repr(v: Py, plain = false): string {
  if (v === null) return "None";
  if (v === true) return "True";
  if (v === false) return "False";
  if (typeof v === "string") return plain ? v : JSON.stringify(v);
  if (Array.isArray(v)) return `[${v.map((x) => repr(x)).join(", ")}]`;
  if (typeof v === "object") return `{${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${repr(x)}`).join(", ")}}`;
  return String(v);
}

class Parser {
  i = 0;
  constructor(private t: Tok[], private env: Env) {}
  cur(): Tok { return this.t[this.i]; }
  peek(v: string): boolean { const t = this.t[this.i]; return t.v === v && (t.k === "op" || t.k === "name"); }
  eat(v: string) { if (!this.peek(v)) throw new Unknown(`se esperaba ${v}`); this.i++; }
  next() { return this.t[this.i++]; }

  expr(): Py {
    const v = this.or();
    if (this.peek("if")) {
      this.i++;
      const c = this.or();
      this.eat("else");
      const o = this.expr();
      return truthy(c) ? v : o;
    }
    return v;
  }
  or(): Py {
    let v = this.and();
    while (this.peek("or")) {
      this.i++;
      if (truthy(v)) this.skip(["or"]); // Python no evalúa la derecha: puede tener nombres desconocidos
      else v = this.and();
    }
    return v;
  }
  and(): Py {
    let v = this.not();
    while (this.peek("and")) {
      this.i++;
      if (!truthy(v)) this.skip(["and", "or"]);
      else v = this.not();
    }
    return v;
  }
  /** Saltea un operando sin evaluarlo (cortocircuito de and/or). */
  skip(stops: string[]) {
    let depth = 0;
    for (; this.i < this.t.length; this.i++) {
      const t = this.t[this.i];
      if (t.k === "end") return;
      if (t.k === "op" && "([{".includes(t.v)) depth++;
      else if (t.k === "op" && ")]}".includes(t.v)) { if (depth === 0) return; depth--; }
      else if (depth === 0 && (t.k === "op" || t.k === "name") && [...stops, "if", "else", ",", ":"].includes(t.v)) return;
    }
  }
  not(): Py {
    if (this.peek("not")) { this.i++; return !truthy(this.not()); }
    return this.cmp();
  }
  cmp(): Py {
    let left = this.add();
    let result: boolean | null = null;
    for (;;) {
      let op = "";
      const t = this.cur();
      if (t.k === "op" && ["==", "!=", "<", ">", "<=", ">="].includes(t.v)) { op = t.v; this.i++; }
      else if (this.peek("in")) { op = "in"; this.i++; }
      else if (this.peek("not") && this.t[this.i + 1]?.v === "in") { op = "not in"; this.i += 2; }
      else if (this.peek("is")) { this.i++; op = "is"; if (this.peek("not")) { this.i++; op = "is not"; } }
      else break;
      const right = this.add();
      let r: boolean;
      switch (op) {
        case "==": case "is": r = eq(left, right); break;
        case "!=": case "is not": r = !eq(left, right); break;
        case "<": r = typeof left === "string" && typeof right === "string" ? left < right : num(left) < num(right); break;
        case ">": r = typeof left === "string" && typeof right === "string" ? left > right : num(left) > num(right); break;
        case "<=": r = num(left) <= num(right); break;
        case ">=": r = num(left) >= num(right); break;
        default: {
          let has: boolean;
          if (typeof right === "string") has = right.includes(String(left));
          else if (Array.isArray(right)) has = right.some((x) => eq(x, left));
          else if (right && typeof right === "object") has = String(left) in right;
          else throw new Unknown("in");
          r = op === "in" ? has : !has;
        }
      }
      result = (result ?? true) && r;
      left = right;
    }
    return result ?? left;
  }
  add(): Py {
    let v = this.mul();
    for (;;) {
      if (this.peek("+")) {
        this.i++;
        const r = this.mul();
        if (typeof v === "string" && typeof r === "string") v = v + r;
        else if (Array.isArray(v) && Array.isArray(r)) v = [...v, ...r];
        else v = num(v) + num(r);
      } else if (this.peek("-")) { this.i++; v = num(v) - num(this.mul()); }
      else return v;
    }
  }
  mul(): Py {
    let v = this.unary();
    for (;;) {
      const t = this.cur();
      if (t.k !== "op" || !["*", "/", "//", "%"].includes(t.v)) return v;
      this.i++;
      const r = this.unary();
      if (t.v === "*") v = typeof v === "string" ? v.repeat(num(r)) : num(v) * num(r);
      else if (t.v === "/") v = num(v) / num(r);
      else if (t.v === "//") v = Math.floor(num(v) / num(r));
      else v = ((num(v) % num(r)) + num(r)) % num(r);
    }
  }
  unary(): Py {
    if (this.peek("-")) { this.i++; return -num(this.unary()); }
    if (this.peek("+")) { this.i++; return num(this.unary()); }
    const b = this.postfix();
    if (this.peek("**")) { this.i++; return num(b) ** num(this.unary()); }
    return b;
  }
  postfix(): Py {
    const t = this.cur();
    let v: Py;
    let name: string | null = null;
    if (t.k === "name" && !["True", "False", "None", "not"].includes(t.v)) {
      this.i++;
      name = t.v;
      // persistent.x, store.x: se tratan como un nombre con punto
      while (this.peek(".") && this.t[this.i + 1]?.k === "name") {
        name += "." + this.t[this.i + 1].v;
        this.i += 2;
      }
      if (this.peek("(")) {
        const args = this.args();
        const f = FUNCS[name];
        if (!f) throw new Unknown(`${name}()`);
        v = f(args);
      } else {
        const short = name.replace(/^store\./, "");
        if (short in this.env) v = this.env[short];
        else if (name.startsWith("persistent.")) v = null; // Ren'Py: persistente sin valor = None
        else throw new Unknown(name);
      }
    } else v = this.atom();
    while (this.peek("[")) {
      this.i++;
      const k = this.expr();
      this.eat("]");
      if (Array.isArray(v) || typeof v === "string") {
        const n = num(k);
        v = (v as Py[])[n < 0 ? v.length + n : n] ?? (() => { throw new Unknown("índice"); })();
      } else if (v && typeof v === "object" && String(k) in v) v = v[String(k)];
      else throw new Unknown("índice");
    }
    if (this.peek(".") || this.peek("(")) throw new Unknown("método");
    return v;
  }
  args(): Py[] {
    this.eat("(");
    const a: Py[] = [];
    while (!this.peek(")")) {
      if (this.cur().k === "name" && this.t[this.i + 1]?.v === "=") throw new Unknown("kwargs");
      a.push(this.expr());
      if (!this.peek(")")) this.eat(",");
    }
    this.eat(")");
    return a;
  }
  atom(): Py {
    const t = this.next();
    if (t.k === "num") return Number(t.v);
    if (t.k === "str") {
      let s = t.v;
      while (this.cur().k === "str") s += this.next().v;
      return s;
    }
    if (t.v === "True") return true;
    if (t.v === "False") return false;
    if (t.v === "None") return null;
    if (t.v === "(" || t.v === "[") {
      const close = t.v === "(" ? ")" : "]";
      const items: Py[] = [];
      let tuple = t.v === "[";
      while (!this.peek(close)) {
        items.push(this.expr());
        if (!this.peek(close)) { this.eat(","); tuple = true; }
      }
      this.eat(close);
      return tuple ? items : items[0];
    }
    if (t.v === "{") {
      const o: Record<string, Py> = {};
      const set: Py[] = [];
      while (!this.peek("}")) {
        const k = this.expr();
        if (this.peek(":")) { this.i++; o[String(k)] = this.expr(); } else set.push(k);
        if (!this.peek("}")) this.eat(",");
      }
      this.eat("}");
      return set.length ? set : o;
    }
    throw new Unknown(`no entiendo ${t.v}`);
  }
}

/** Evalúa una expresión. Tira Unknown si no se puede. */
export function evaluate(src: string, env: Env): Py {
  const p = new Parser(lex(src), env);
  const v = p.expr();
  if (p.cur().k !== "end") throw new Unknown("sobra texto");
  return v;
}

export function evalBool(src: string, env: Env): boolean {
  return truthy(evaluate(src, env));
}

/** Convierte el valor por defecto de una variable (texto Python) a valor, o null si no se puede. */
export function parseDefault(src: string | null): Py | undefined {
  if (src == null) return undefined;
  try {
    return evaluate(src, {});
  } catch {
    return undefined;
  }
}

export type ExecResult = { changed: string[]; skipped: string[] };

/**
 * Ejecuta un bloque `$ ...` / `python:` línea por línea. Solo aplica asignaciones simples
 * (`x = expr`, `x += expr`, `a = b = expr`); lo demás (llamadas a renpy, etc.) se saltea.
 * Una asignación cuyo valor no se puede calcular deja la variable como desconocida (se borra).
 */
export function execPython(code: string, env: Env): ExecResult {
  const changed: string[] = [];
  const skipped: string[] = [];
  for (const raw of code.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const aug = /^((?:store\.|persistent\.)?[A-Za-z_]\w*)\s*(\+|-|\*|\/)=\s*(.+)$/.exec(line);
    const asg = /^((?:(?:store\.|persistent\.)?[A-Za-z_]\w*\s*=\s*)+)(?!=)(.+)$/.exec(line);
    try {
      if (aug) {
        const name = aug[1].replace(/^store\./, "");
        const cur = name in env ? env[name] : (() => { throw new Unknown(name); })();
        const r = evaluate(aug[3], env);
        env[name] = evaluate(`a ${aug[2]} b`, { a: cur, b: r });
        changed.push(name);
      } else if (asg && !/^[A-Za-z_]\w*\s*==/.test(line)) {
        const names = asg[1].split("=").map((s) => s.trim().replace(/^store\./, "")).filter(Boolean);
        let v: Py | undefined;
        try {
          v = evaluate(asg[2], env);
        } catch {
          v = undefined;
        }
        for (const n of names) {
          if (v === undefined) delete env[n];
          else env[n] = v;
          changed.push(n);
        }
        if (v === undefined) skipped.push(line);
      } else skipped.push(line);
    } catch {
      skipped.push(line);
      if (aug) delete env[aug[1].replace(/^store\./, "")];
    }
  }
  return { changed, skipped };
}
