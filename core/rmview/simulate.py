"""Simulador de rutas.

Recorre el juego como si se jugara todas las partidas posibles, con los
valores reales de las variables, para responder:
- ¿Se puede llegar a cada final? ¿Con qué decisiones (la ruta más corta)?
- ¿A qué finales puede llevar cada opción de un menú?
- ¿Hay opciones que nunca aparecen?

Funciona así:
1. Cada archivo se "compila" a una lista lineal de instrucciones
   (py, jump, call, ret, br, goto, menu, screen...).
2. Se exploran los estados en anchura (BFS) — así la primera ruta hallada a
   cada final es la de menos pasos. Un estado es (posición, pila de calls,
   variables). Si un estado ya se visitó, no se repite.
3. Las expresiones se evalúan con un evaluador propio que solo entiende
   aritmética, comparaciones y unas pocas funciones puras. Nunca se ejecuta
   el código del juego. Si algo no se puede calcular queda "desconocido" y,
   si una condición depende de eso, se exploran las dos ramas.
"""

from __future__ import annotations

import ast
import operator
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from . import model as m
from . import pyexpr


class _Unknown:
    def __repr__(self) -> str:
        return "?"


UNKNOWN = _Unknown()

MAX_STEPS = 400_000
MAX_SECONDS = 12.0
MAX_EXAMPLES = 3
MAX_STACK = 60
RUN_BUDGET = 20_000
MAX_QUEUE = 20_000      # caminos pendientes a la vez (cada uno guarda sus variables)
MAX_STATES = 100_000    # puntos de control distintos visitados
WIDEN_AFTER = 6         # variantes por punto antes de juntar las variables que difieren
GIVE_UP_AFTER = 20      # variantes por punto antes de olvidar todo lo que el juego modifica

SAFE_FUNCS = {"len": len, "min": min, "max": max, "abs": abs, "int": int, "float": float, "str": str,
              "bool": bool, "round": round, "sum": sum}
MUTATING = {"append", "extend", "insert", "remove", "pop", "clear", "add", "discard", "update", "setdefault",
            "sort", "reverse"}
BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.BitOr: operator.or_, ast.BitAnd: operator.and_, ast.BitXor: operator.xor,
}
CMP = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_, ast.IsNot: operator.is_not,
}


# ------------------------------------------------------------ evaluador

def truth(v):
    if v is UNKNOWN:
        return UNKNOWN
    try:
        return bool(v)
    except Exception:
        return UNKNOWN


def ev(node: ast.AST, env: dict):
    t = type(node)
    if t is ast.Constant:
        return node.value
    if t is ast.Name:
        return env.get(node.id, UNKNOWN)
    if t is ast.Attribute:
        name = pyexpr.dotted(node)
        if name is None:
            return UNKNOWN
        if name in env:
            return env[name]
        return None if name.startswith("persistent.") else UNKNOWN
    if t is ast.BoolOp:
        is_and = isinstance(node.op, ast.And)
        unknown = False
        last = None
        for sub in node.values:
            last = ev(sub, env)
            tv = truth(last)
            if tv is UNKNOWN:
                unknown = True
            elif tv is (not is_and):  # `and` corta en falso, `or` en verdadero
                return UNKNOWN if unknown else last
        return UNKNOWN if unknown else last
    if t is ast.UnaryOp:
        v = ev(node.operand, env)
        if v is UNKNOWN:
            return UNKNOWN
        try:
            if isinstance(node.op, ast.Not):
                return not v
            if isinstance(node.op, ast.USub):
                return -v
            if isinstance(node.op, ast.UAdd):
                return +v
            if isinstance(node.op, ast.Invert):
                return ~v
        except Exception:
            return UNKNOWN
        return UNKNOWN
    if t is ast.BinOp:
        a, b = ev(node.left, env), ev(node.right, env)
        fn = BIN.get(type(node.op))
        if a is UNKNOWN or b is UNKNOWN or fn is None:
            return UNKNOWN
        if fn is operator.pow and isinstance(b, (int, float)) and abs(b) > 64:
            return UNKNOWN
        if fn is operator.mul and (isinstance(a, (str, list, tuple)) or isinstance(b, (str, list, tuple))):
            n = b if isinstance(b, int) else a
            if isinstance(n, int) and n > 10_000:
                return UNKNOWN
        try:
            return fn(a, b)
        except Exception:
            return UNKNOWN
    if t is ast.Compare:
        left = ev(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = ev(comp, env)
            fn = CMP.get(type(op))
            if left is UNKNOWN or right is UNKNOWN or fn is None:
                return UNKNOWN
            try:
                if not fn(left, right):
                    return False
            except Exception:
                return UNKNOWN
            left = right
        return True
    if t is ast.IfExp:
        c = truth(ev(node.test, env))
        if c is UNKNOWN:
            a, b = ev(node.body, env), ev(node.orelse, env)
            return a if (a is not UNKNOWN and a == b) else UNKNOWN
        return ev(node.body if c else node.orelse, env)
    if t in (ast.Tuple, ast.List, ast.Set):
        vals = [ev(e, env) for e in node.elts]
        if any(v is UNKNOWN for v in vals):
            return UNKNOWN
        try:
            return tuple(vals) if t is ast.Tuple else (list(vals) if t is ast.List else set(vals))
        except Exception:
            return UNKNOWN
    if t is ast.Dict:
        if any(k is None for k in node.keys):
            return UNKNOWN
        ks = [ev(k, env) for k in node.keys]
        vs = [ev(v, env) for v in node.values]
        if any(x is UNKNOWN for x in ks + vs):
            return UNKNOWN
        try:
            return dict(zip(ks, vs))
        except Exception:
            return UNKNOWN
    if t is ast.Subscript:
        v, k = ev(node.value, env), ev(node.slice, env)
        if v is UNKNOWN or k is UNKNOWN:
            return UNKNOWN
        try:
            return v[k]
        except Exception:
            return UNKNOWN
    if t is ast.Call:
        fname = pyexpr.dotted(node.func)
        fn = SAFE_FUNCS.get(fname or "")
        if fn is None or node.keywords:
            return UNKNOWN
        args = [ev(a, env) for a in node.args]
        if any(a is UNKNOWN for a in args):
            return UNKNOWN
        try:
            return fn(*args)
        except Exception:
            return UNKNOWN
    return UNKNOWN


def _targets(node: ast.AST) -> list[str]:
    """Nombres a los que se asigna dentro de un bloque (para marcarlos desconocidos)."""
    out = []
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For)):
            tgts = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
            for t in tgts:
                for n in ast.walk(t):
                    name = pyexpr.dotted(n) if isinstance(n, (ast.Name, ast.Attribute)) else None
                    if name:
                        out.append(name)
        elif isinstance(sub, (ast.FunctionDef, ast.ClassDef)):
            out.append(sub.name)
    return out


def _assign(t: ast.AST, v, env: dict) -> None:
    if isinstance(t, (ast.Name, ast.Attribute)):
        name = pyexpr.dotted(t)
        if name:
            env[name] = v
    elif isinstance(t, (ast.Tuple, ast.List)):
        try:
            vals = list(v) if v is not UNKNOWN else None
        except Exception:
            vals = None
        if vals is not None and len(vals) == len(t.elts):
            for sub, val in zip(t.elts, vals):
                _assign(sub, val, env)
        else:
            for sub in t.elts:
                _assign(sub, UNKNOWN, env)
    elif isinstance(t, ast.Subscript):
        name = pyexpr.dotted(t.value)
        if not name:
            return
        base, key = env.get(name, UNKNOWN), ev(t.slice, env)
        if isinstance(base, (dict, list)) and key is not UNKNOWN:
            try:
                copy = base.copy()
                copy[key] = v
                env[name] = copy
                return
            except Exception:
                pass
        env[name] = UNKNOWN


def exec_stmts(stmts: list[ast.stmt], env: dict) -> None:
    for s in stmts:
        if isinstance(s, ast.Assign):
            v = ev(s.value, env)
            for t in s.targets:
                _assign(t, v, env)
        elif isinstance(s, ast.AugAssign):
            fn = BIN.get(type(s.op))
            if isinstance(s.target, ast.Subscript):
                _assign(s.target, UNKNOWN, env)
                continue
            cur = ev(s.target, env) if isinstance(s.target, (ast.Name, ast.Attribute)) else UNKNOWN
            if isinstance(s.target, ast.Attribute) and cur is None and not (pyexpr.dotted(s.target) or "") in env:
                cur = UNKNOWN
            val = ev(s.value, env)
            try:
                new = fn(cur, val) if fn and cur is not UNKNOWN and val is not UNKNOWN else UNKNOWN
            except Exception:
                new = UNKNOWN
            _assign(s.target, new, env)
        elif isinstance(s, ast.AnnAssign) and s.value is not None:
            _assign(s.target, ev(s.value, env), env)
        elif isinstance(s, ast.If):
            c = truth(ev(s.test, env))
            if c is UNKNOWN:
                for name in _targets(s):
                    env[name] = UNKNOWN
            else:
                exec_stmts(s.body if c else s.orelse, env)
        elif isinstance(s, ast.Expr):
            call = s.value
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in MUTATING:
                name = pyexpr.dotted(call.func.value)
                if name and name in env:
                    env[name] = UNKNOWN
        elif isinstance(s, (ast.Import, ast.ImportFrom)):
            for a in s.names:
                env[(a.asname or a.name).split(".")[0]] = UNKNOWN
        elif isinstance(s, ast.Delete):
            for t in s.targets:
                name = pyexpr.dotted(t)
                if name:
                    env.pop(name, None)
        elif isinstance(s, (ast.Pass, ast.Global, ast.Nonlocal)):
            continue
        else:  # for, while, with, try, def, class...
            for name in _targets(s):
                env[name] = UNKNOWN


# ------------------------------------------------------------ compilación

@dataclass
class Ins:
    op: str
    a: object = None
    b: object = None
    label: str | None = None
    line: int = 0


class Program:
    def __init__(self) -> None:
        self.code: dict[str, list[Ins]] = {}
        self.labels: dict[str, tuple[str, int]] = {}

    def compile_file(self, path: str, stmts: list[m.Stmt]) -> None:
        code: list[Ins] = []
        cur = [None]

        def emit(op, a=None, b=None, line=0) -> int:
            code.append(Ins(op, a, b, cur[0], line))
            return len(code) - 1

        def block(sts: list[m.Stmt]) -> None:
            for st in sts:
                if isinstance(st, m.Label):
                    cur[0] = st.name
                    self.labels.setdefault(st.name, (path, len(code)))
                    block(st.block)
                elif isinstance(st, m.Python):
                    if not st.init:
                        emit("py", st.code, line=st.line)
                elif isinstance(st, m.Jump):
                    emit("jump", st.target, st.expression, st.line)
                elif isinstance(st, m.Call):
                    emit("call", st.target, st.expression, st.line)
                elif isinstance(st, m.Return):
                    emit("ret", line=st.line)
                elif isinstance(st, m.If):
                    gotos = []
                    for e in st.entries:
                        if e.condition is None:
                            block(e.block)
                        else:
                            br = emit("br", e.condition, None, e.line)
                            block(e.block)
                            gotos.append(emit("goto"))
                            code[br].b = len(code)
                    for g in gotos:
                        code[g].a = len(code)
                elif isinstance(st, m.While):
                    start = len(code)
                    br = emit("br", st.condition, None, st.line)
                    block(st.block)
                    emit("goto", start)
                    code[br].b = len(code)
                elif isinstance(st, m.Menu):
                    mid = f"menu:{st.file}:{st.line}"
                    mi = emit("menu", mid, None, st.line)
                    if st.name:
                        self.labels.setdefault(st.name, (path, mi))
                    choices, gotos = [], []
                    for idx, ch in enumerate(st.choices):
                        start = len(code)
                        block(ch.block)
                        gotos.append(emit("goto"))
                        choices.append((f"{mid}#{idx}", ch.text, ch.condition, start))
                    code[mi].b = choices
                    for g in gotos:
                        code[g].a = len(code)
                elif isinstance(st, m.CallScreen):
                    emit("screen", st.screen, line=st.line)

        block(stmts)
        emit("eof")
        self.code[path] = code


# ------------------------------------------------------------ ejecución

@dataclass
class Run:
    file: str
    pc: int
    stack: tuple
    env: dict
    path: tuple
    node: int
    seg: tuple


_WAIT_SCREEN = re.compile(r"ui\.interact\s*\(|renpy\.call_screen\s*\(")
_CALL_SCREEN = re.compile(r"""^\s*([A-Za-z_][\w.]*)\s*=\s*renpy\.call_screen\(\s*["'](\w+)["']""")


def _envkey(env: dict) -> str:
    return repr(sorted(env.items(), key=lambda kv: kv[0]))


def _names_read(tree: ast.AST) -> set[str]:
    """Variables que lee una expresión o bloque (nombres simples y con puntos)."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            d = pyexpr.dotted(n)
            if d:
                out.add(d)
    return out


def _join(a: dict, b: dict) -> dict:
    """Une dos estados: lo que difiere pasa a ser desconocido."""
    out = {}
    for k in a.keys() | b.keys():
        va, vb = a.get(k, UNKNOWN), b.get(k, UNKNOWN)
        out[k] = va if va is not UNKNOWN and repr(va) == repr(vb) else UNKNOWN
    return out


def _json_value(v):
    if v is UNKNOWN:
        return "?"
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return repr(v)


class Simulator:
    def __init__(self, files: list[tuple[str, list[m.Stmt]]], init_exprs: list[tuple[str, str]],
                 screen_refs: dict[str, list[str]], tracked: list[str],
                 screen_returns: dict[str, list[str]] | None = None):
        self.prog = Program()
        for path, stmts in files:
            self.prog.compile_file(path, stmts)
        self.screen_refs = screen_refs
        # Valores que devuelve cada pantalla con Return("..."): muchos juegos hacen
        # `$ destino = renpy.call_screen("mapa")` y después `jump expression destino`.
        self.screen_returns = screen_returns or {}
        self.screens_no_return: set[str] = set()
        self.hubs: set[str] = set()
        self.tracked = tracked
        self._ast_cache: dict[tuple[str, str], ast.AST | None] = {}
        self._refs_cache: dict[str, tuple] = {}
        self.env0: dict = {}
        for name, expr in init_exprs:
            self.env0[name] = self.eval(expr, self.env0)
        # Solo importan las variables que deciden algo (condiciones, saltos dinámicos) y las
        # que las alimentan. Las demás no cambian el camino: no se guardan ni se comparan.
        self.relevant = self._relevant_vars()
        self.env0 = {k: v for k, v in self.env0.items() if k in self.relevant}
        self.may_return = self._returning_labels()
        self._leaf_memo: dict[str, bool] = {}
        self._leaf_cache: dict[tuple, list[dict]] = {}
        self._leaf_io: dict[str, tuple] = {}

    # --------------------------------------------- subrutinas "hoja" (resumidas)
    def is_leaf(self, label: str) -> bool:
        """Subrutina sin menús, pantallas, saltos dinámicos ni finales: solo calcula y vuelve.

        Se ejecuta de una vez y se guarda el resultado, en vez de explorarla en cada lugar
        donde se la llama (las de mostrar sprites se llaman desde cientos de lugares).
        También se anotan las variables que lee y las que puede cambiar, para cachear el
        resultado solo por lo que de verdad usa.
        """
        if label in self._leaf_memo:
            return self._leaf_memo[label]
        loc = self.prog.labels.get(label)
        ok = loc is not None
        reads: set[str] = set()
        writes: set[str] = set()
        if ok:
            f, start = loc
            code = self.prog.code[f]
            seen, work = set(), [start]

            def enter(name: str) -> bool:
                tgt = self.prog.labels.get(name)
                if tgt is None or tgt[0] != f:
                    return False
                work.append(tgt[1])
                return True

            while work and ok:
                pc = work.pop()
                if pc in seen or pc >= len(code):
                    continue
                seen.add(pc)
                if len(seen) > 3000:
                    ok = False
                    break
                ins = code[pc]
                op = ins.op
                if op in ("ret", "eof"):
                    continue
                if op in ("menu", "screen"):
                    ok = False
                elif op == "goto":
                    work.append(ins.a)
                elif op == "br":
                    tree = self.parse(ins.a, "eval")
                    if tree is not None:
                        reads |= _names_read(tree)
                    work += [pc + 1, ins.b]
                elif op in ("jump", "call"):
                    ok = not ins.b and enter(ins.a)
                    if op == "call":
                        work.append(pc + 1)
                elif op == "py":
                    jumps, calls, ends = self.refs(ins.a)
                    if jumps or ends or _CALL_SCREEN.match(ins.a):
                        ok = False
                    else:
                        tree = self.parse(ins.a, "exec")
                        if tree is not None:
                            names = _names_read(tree)
                            reads |= names
                            writes |= names  # por las dudas: todo lo que toca puede cambiar
                        ok = all(enter(c) for c in calls[:1])
                        work.append(pc + 1)
                else:
                    work.append(pc + 1)
        rel = self.relevant
        self._leaf_memo[label] = ok
        self._leaf_io[label] = (sorted(reads & rel), writes & rel)
        return ok

    def leaf_result(self, label: str, env: dict) -> list[dict]:
        """Cambios posibles en las variables al volver de una subrutina hoja.

        Cacheado por los valores de las variables que la subrutina lee; devuelve solo las
        que puede modificar.
        """
        reads, writes = self._leaf_io[label]
        start_env = {k: env[k] for k in reads if k in env}
        key = (label, _envkey(start_env))
        if key in self._leaf_cache:
            return self._leaf_cache[key]
        f, pc = self.prog.labels[label]
        outs: dict[str, dict] = {}
        work = [(pc, (), dict(start_env))]
        budget = 20_000
        while work:
            pc, stack, e = work.pop()
            while True:
                budget -= 1
                self.leaf_steps += 1
                if budget <= 0:
                    work = []
                    outs = {"x": {k: UNKNOWN for k in writes}}
                    break
                ins = self.prog.code[f][pc]
                op = ins.op
                if op in ("ret", "eof"):
                    if stack:
                        pc, stack = stack[-1], stack[:-1]
                        continue
                    d = {k: e.get(k, UNKNOWN) for k in writes}
                    outs.setdefault(_envkey(d), d)
                    break
                if op == "goto":
                    pc = ins.a
                elif op == "jump":
                    pc = self.prog.labels[ins.a][1]
                elif op == "call":
                    stack, pc = stack + (pc + 1,), self.prog.labels[ins.a][1]
                elif op == "br":
                    c = truth(self.eval(ins.a, e))
                    if c is UNKNOWN:
                        work.append((ins.b, stack, dict(e)))
                        pc += 1
                    else:
                        pc = pc + 1 if c else ins.b
                elif op == "py":
                    self.run_code(ins.a, e)
                    calls = self.refs(ins.a)[1]
                    if calls:
                        stack, pc = stack + (pc + 1,), self.prog.labels[calls[0]][1]
                    else:
                        pc += 1
                else:
                    pc += 1
        res = list(outs.values())
        if len(res) > 8:  # demasiados resultados: se juntan en uno
            joined = res[0]
            for o in res[1:]:
                joined = _join(joined, o)
            res = [joined]
        self._leaf_cache[key] = res
        return res

    def call_leaf(self, r: Run, label: str) -> bool:
        """Si `label` es una hoja, aplica su resultado y sigue después del call. Devuelve False si no lo es."""
        if label not in self.prog.labels or not self.is_leaf(label):
            return False
        outs = self.leaf_result(label, r.env)
        if not outs:
            return False
        for o in outs[1:]:
            env = dict(r.env)
            env.update(o)
            self.queue.append(Run(r.file, r.pc + 1, r.stack, env, r.path, r.node, r.seg))
        r.env = dict(r.env)
        r.env.update(outs[0])
        r.pc += 1
        return True

    def _returning_labels(self) -> set[str]:
        """Labels desde las que se puede llegar a un `return` (o al fin del archivo).

        Un `call` a una label que nunca vuelve es en la práctica un `jump`: no hace falta
        guardar el punto de regreso, y así la pila no crece en los juegos de exploración.
        """
        prog = self.prog
        rev: dict[tuple, list[tuple]] = defaultdict(list)
        goal: list[tuple] = []

        def edge(a: tuple, label: str | None) -> None:
            loc = prog.labels.get(label) if label else None
            if loc:
                rev[loc].append(a)

        for f, code in prog.code.items():
            for pc, ins in enumerate(code):
                here = (f, pc)
                nxt = (f, pc + 1)
                op = ins.op
                if op in ("ret", "eof"):
                    goal.append(here)
                elif op == "goto":
                    rev[(f, ins.a)].append(here)
                elif op == "jump":
                    if ins.b:
                        goal.append(here)  # salto dinámico: no se sabe, se asume que puede volver
                    else:
                        edge(here, ins.a)
                elif op == "br":
                    rev[nxt].append(here)
                    rev[(f, ins.b)].append(here)
                elif op == "menu":
                    for c in ins.b or []:
                        rev[(f, c[3])].append(here)
                elif op == "py":
                    jumps, calls, ends = self.refs(ins.a)
                    if jumps:
                        for t in jumps:
                            edge(here, t)
                    elif not ends:
                        rev[nxt].append(here)
                else:  # call, screen y el resto siguen en la instrucción siguiente
                    rev[nxt].append(here)
                    if op == "screen":
                        for t in self.screen_refs.get(ins.a, []):
                            edge(here, t)
        seen = set(goal)
        work = list(goal)
        while work:
            n = work.pop()
            for p in rev.get(n, ()):
                if p not in seen:
                    seen.add(p)
                    work.append(p)
        return {name for name, loc in prog.labels.items() if loc in seen}

    def _relevant_vars(self) -> set[str]:
        rel: set[str] = set()
        assigns: list[tuple[set[str], set[str]]] = []
        for code in self.prog.code.values():
            for ins in code:
                exprs = []
                if ins.op == "br":
                    exprs.append(ins.a)
                elif ins.op == "menu":
                    exprs += [c[2] for c in ins.b or [] if c[2]]
                elif ins.op in ("jump", "call") and ins.b:
                    exprs.append(ins.a)
                elif ins.op == "py":
                    tree = self.parse(ins.a, "exec")
                    if tree is None:
                        continue
                    for s in ast.walk(tree):
                        if isinstance(s, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and s.value is not None:
                            tg = s.targets if isinstance(s, ast.Assign) else [s.target]
                            assigns.append((set().union(*(_names_read(t) for t in tg)), _names_read(s.value)))
                for e in exprs:
                    tree = self.parse(e, "eval")
                    if tree is not None:
                        rel |= _names_read(tree)
        changed = True
        while changed:
            changed = False
            for targets, reads in assigns:
                if targets & rel and not reads <= rel:
                    rel |= reads
                    changed = True
        self.assigned = set().union(*(t for t, _ in assigns)) & rel if assigns else set()
        return rel

    def parse(self, src: str, mode: str):
        key = (src, mode)
        if key not in self._ast_cache:
            try:
                code = pyexpr.py_source(src)
                self._ast_cache[key] = ast.parse(code.strip() if mode == "eval" else code, mode=mode)
            except (SyntaxError, ValueError):
                self._ast_cache[key] = None
        return self._ast_cache[key]

    def eval(self, src: str, env: dict):
        tree = self.parse(src, "eval")
        return ev(tree.body, env) if tree is not None else UNKNOWN

    def run_code(self, src: str, env: dict) -> None:
        tree = self.parse(src, "exec")
        if tree is not None:
            exec_stmts(tree.body, env)

    def refs(self, code: str) -> tuple:
        if code not in self._refs_cache:
            r = pyexpr.label_refs(code)
            self._refs_cache[code] = (r["jump"], r["call"], pyexpr.ends_game(code))
        return self._refs_cache[code]

    # -------------------------------------------------------------
    def run(self, entry: str = "start") -> dict:
        self.steps = 0
        self.keys: dict[tuple, int] = {}
        self.edges: list[tuple[int, int, tuple]] = []
        self.terminals: list[tuple[int, tuple, str]] = []
        self.examples: dict[str, list] = defaultdict(list)
        self.counts: dict[str, int] = defaultdict(int)
        self.dead: dict[tuple, dict] = {}
        self.offered: set[str] = set()
        self.menus_reached: set[str] = set()
        self.leaf_steps = 0
        self.loc_states: dict[tuple, int] = defaultdict(int)
        self.widened: dict[tuple, dict] = {}
        start_time = time.monotonic()

        if entry not in self.prog.labels:
            return {"complete": False, "steps": 0, "states": 0, "entry": None, "endings": [], "choices": {},
                    "dead_ends": [], "reason": "No hay label 'start'"}

        f, pc = self.prog.labels[entry]
        self.queue: deque[Run] = deque([Run(f, pc, (), dict(self.env0), (), -1, ())])
        stop = None
        while self.queue:
            if self.steps >= MAX_STEPS:
                stop = "se alcanzó el máximo de pasos"
            elif len(self.queue) > MAX_QUEUE:
                stop = "demasiados caminos a la vez"
            elif len(self.keys) > MAX_STATES:
                stop = "demasiados estados distintos"
            elif time.monotonic() - start_time > MAX_SECONDS:
                stop = "se alcanzó el tiempo máximo"
            if stop:
                break
            self.advance(self.queue.popleft())
        complete = not self.queue
        self.queue = deque()  # liberar memoria antes de armar el resultado
        return self.result(entry, complete, stop)

    def jump_to(self, r: Run, target: str, dynamic: bool) -> bool:
        if dynamic:
            v = self.eval(target, r.env)
            if not isinstance(v, str):
                self.dead_end(r, "salto dinámico que no se pudo calcular")
                return False
            target = v
        loc = self.prog.labels.get(target)
        if loc is None:
            self.dead_end(r, f"salta a '{target}', que no existe")
            return False
        if target in self.hubs:  # pantalla final compartida: el final es la label que salta acá
            here = self.prog.code[r.file][r.pc].label
            if here != target:
                self.ending(r, here, f"termina en {target}")
                return False
        r.file, r.pc = loc
        return True

    def push(self, r: Run, target: str) -> bool:
        """Guarda a dónde volver antes de un call (marco: archivo, pc, label llamada, label que llama).

        Patrón muy común: `menu_patio` hace `call casa` y `casa` termina con `jump menu_patio`
        sin volver nunca. Si la ejecución está de nuevo en una label que ya tiene un call
        abierto en la pila (o se llama otra vez a una label abierta), volvió por un salto:
        esos marcos nunca se van a usar y se descartan, así la pila no crece sin fin.
        """
        if target in self.prog.labels and target not in self.may_return:
            return True  # nunca vuelve: es un jump
        caller = self.prog.code[r.file][r.pc].label
        for i, fr in enumerate(r.stack):
            if fr[2] == target or fr[3] == caller:
                r.stack = r.stack[:i]
                break
        if len(r.stack) >= MAX_STACK:
            self.dead_end(r, "demasiados calls anidados")
            return False
        r.stack = r.stack + ((r.file, r.pc + 1, target, caller),)
        return True

    def dead_end(self, r: Run, reason: str) -> None:
        ins = self.prog.code[r.file][r.pc]
        key = (ins.label, ins.line, reason)
        if key not in self.dead:
            self.dead[key] = {"label": ins.label, "line": ins.line, "reason": reason}

    def ending(self, r: Run, label: str | None, reason: str) -> None:
        label = label or "?"
        self.terminals.append((r.node, r.seg, label))
        self.counts[label] += 1
        if len(self.examples[label]) < MAX_EXAMPLES:
            self.examples[label].append({
                "steps": list(r.path),
                "vars": {k: _json_value(r.env[k]) for k in self.tracked if k in r.env},
                "reason": reason,
            })

    def fork(self, r: Run, pc: int, step: dict | None, choice: str | None = None, file: str | None = None) -> None:
        rel = self.relevant
        self.queue.append(Run(
            file or r.file, pc, r.stack, {k: v for k, v in r.env.items() if k in rel},
            r.path + ((step,) if step else ()), r.node, r.seg + ((choice,) if choice else ()),
        ))

    def advance(self, r: Run) -> None:
        budget = RUN_BUDGET
        prog = self.prog
        while True:
            budget -= 1
            self.steps += 1
            if budget <= 0:
                self.dead_end(r, "bucle sin decisiones (se cortó la simulación)")
                return
            code = prog.code[r.file]
            ins = code[r.pc]
            op = ins.op

            if op in ("menu", "br", "jump", "call", "screen"):
                rel = self.relevant
                env = {k: v for k, v in r.env.items() if k in rel}
                at = (r.file, r.pc)
                if self.loc_states[at] >= GIVE_UP_AFTER:
                    # Último recurso: en este punto solo se recuerdan las constantes.
                    env = {k: (UNKNOWN if k in self.assigned else v) for k, v in env.items()}
                elif self.loc_states[at] >= WIDEN_AFTER:
                    # Demasiadas variantes en el mismo punto: se juntan, y lo que difiere
                    # pasa a ser desconocido. Así cada punto tiene una cantidad acotada de estados.
                    w = self.widened.get(at)
                    env = _join(w, env) if w is not None else env
                    self.widened[at] = env
                r.env = env
                key = ((r.file, r.pc, r.stack), _envkey(env))
                nid = self.keys.get(key)
                if nid is not None:
                    self.edges.append((r.node, nid, r.seg))
                    return
                nid = len(self.keys)
                self.keys[key] = nid
                self.loc_states[at] += 1
                self.edges.append((r.node, nid, r.seg))
                r.node, r.seg = nid, ()

            if op == "py":
                m_cs = _CALL_SCREEN.match(ins.a)
                if m_cs and self.screen_returns.get(m_cs.group(2)):
                    var, screen = m_cs.group(1), m_cs.group(2)
                    for val in self.screen_returns[screen]:
                        env = dict(r.env)
                        env[var] = val
                        self.queue.append(Run(r.file, r.pc + 1, r.stack, env,
                                              r.path + ({"t": "screen", "screen": screen, "target": val,
                                                         "label": ins.label},), r.node, r.seg))
                    return
                self.run_code(ins.a, r.env)
                jumps, calls, ends = self.refs(ins.a)
                if calls:
                    if self.call_leaf(r, calls[0]):
                        continue
                    if not self.push(r, calls[0]):
                        return
                    if not self.jump_to(r, calls[0], False):
                        return
                    continue
                uniq = list(dict.fromkeys(jumps))
                if len(uniq) > 1:
                    # varios saltos en un mismo bloque de Python (cada uno tras un `if`): se prueban todos
                    for target in uniq:
                        loc = prog.labels.get(target)
                        if loc:
                            self.fork(r, loc[1], {"t": "assume", "cond": f"el código salta a {target}",
                                                  "value": True, "label": ins.label}, file=loc[0])
                    return
                if uniq:
                    if not self.jump_to(r, uniq[0], False):
                        return
                    continue
                if ends:
                    self.ending(r, ins.label, "reinicio / menú principal")
                    return
                scr = pyexpr.screen_refs(ins.a)
                if scr and _WAIT_SCREEN.search(ins.a):
                    # `renpy.show_screen("x")` + `ui.interact()`: se espera a que se toque algo de la pantalla
                    for sc in scr:
                        for target in self.screen_refs.get(sc, []):
                            loc = prog.labels.get(target)
                            if loc:
                                self.fork(r, loc[1], {"t": "screen", "screen": sc, "target": target,
                                                      "label": ins.label}, file=loc[0])
                    if any(sc in self.screens_no_return for sc in scr):
                        return
                r.pc += 1
            elif op == "goto":
                r.pc = ins.a
            elif op == "jump":
                if not self.jump_to(r, ins.a, bool(ins.b)):
                    return
            elif op == "call":
                if not ins.b and self.call_leaf(r, ins.a):
                    continue
                if not self.push(r, ins.a):
                    return
                if not self.jump_to(r, ins.a, bool(ins.b)):
                    return
            elif op in ("ret", "eof"):
                if r.stack:
                    (r.file, r.pc, _, _), r.stack = r.stack[-1], r.stack[:-1]
                else:
                    self.ending(r, ins.label, "return" if op == "ret" else "fin de archivo")
                    return
            elif op == "br":
                c = truth(self.eval(ins.a, r.env))
                if c is UNKNOWN:
                    self.fork(r, r.pc + 1, {"t": "assume", "cond": ins.a, "value": True, "label": ins.label})
                    self.fork(r, ins.b, {"t": "assume", "cond": ins.a, "value": False, "label": ins.label})
                    return
                r.pc = r.pc + 1 if c else ins.b
            elif op == "menu":
                self.menus_reached.add(ins.a)
                any_choice = False
                for cid, text, cond, start in ins.b or []:
                    ok = truth(self.eval(cond, r.env)) if cond else True
                    if ok is False:
                        continue
                    any_choice = True
                    self.offered.add(cid)
                    step = {"t": "choice", "menu": ins.a, "choice": cid, "text": text, "label": ins.label}
                    if ok is UNKNOWN:
                        step["assumed"] = cond
                    self.fork(r, start, step, cid)
                if not any_choice:
                    self.dead_end(r, "menú sin opciones disponibles")
                return
            elif op == "screen":
                for target in self.screen_refs.get(ins.a, []):
                    loc = prog.labels.get(target)
                    if loc:
                        self.fork(r, loc[1], {"t": "screen", "screen": ins.a, "target": target, "label": ins.label},
                                  file=loc[0])
                rets = self.screen_returns.get(ins.a)
                if rets:  # `call screen x` deja lo que devuelve en _return
                    for val in rets:
                        env = dict(r.env)
                        env["_return"] = val
                        self.queue.append(Run(r.file, r.pc + 1, r.stack, env,
                                              r.path + ({"t": "screen", "screen": ins.a, "target": val,
                                                         "label": ins.label},), r.node, r.seg))
                    return
                if ins.a in self.screens_no_return:
                    return  # la pantalla solo tiene botones que saltan: nunca sigue de largo
                r.pc += 1
            else:
                r.pc += 1

    def result(self, entry: str, complete: bool, stop: str | None) -> dict:
        rev: dict[int, list[int]] = defaultdict(list)
        for a, b, _ in self.edges:
            rev[b].append(a)
        ends_from: dict[int, set[str]] = defaultdict(set)
        work = []
        for a, _, e in self.terminals:
            if e not in ends_from[a]:
                ends_from[a].add(e)
                work.append(a)
        while work:
            n = work.pop()
            for p in rev[n]:
                before = len(ends_from[p])
                ends_from[p] |= ends_from[n]
                if len(ends_from[p]) != before:
                    work.append(p)
        choice_ends: dict[str, set[str]] = defaultdict(set)
        for a, b, seg in self.edges:
            for c in seg:
                choice_ends[c] |= ends_from[b]
        for a, seg, e in self.terminals:
            for c in seg:
                choice_ends[c].add(e)

        choices = {}
        for code in self.prog.code.values():
            for ins in code:
                if ins.op == "menu":
                    for cid, *_ in ins.b or []:
                        choices[cid] = {
                            "endings": sorted(choice_ends.get(cid, ())),
                            "offered": cid in self.offered,
                            "menu_reached": ins.a in self.menus_reached,
                        }
        endings = []
        for label, count in sorted(self.counts.items(), key=lambda kv: kv[0]):
            ex = self.examples[label]
            endings.append({
                "label": label, "count": count, "examples": ex,
                "min_choices": min((sum(1 for s in e["steps"] if s["t"] == "choice") for e in ex), default=0),
            })
        reason = None if complete else stop
        return {
            "complete": complete, "reason": reason, "steps": self.steps, "states": len(self.keys), "entry": entry,
            "endings": endings, "choices": choices, "dead_ends": list(self.dead.values()),
        }
