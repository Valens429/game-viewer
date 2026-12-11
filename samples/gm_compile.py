"""Compilador mínimo de GML a bytecode de GameMaker (versión 17), solo para armar juegos de prueba.

Sirve para que `samples/gm_demo/data.win` traiga código de verdad y para los tests del decompilador: se compila un
GML conocido y se comprueba que `rmview.gmcode` lo reconstruye igual. Genera las mismas formas que el compilador de
GameMaker 2.3+ en los juegos que se miraron (if/else con `bf`, `&&` y `||` con un valor empujado en la rama corta,
`repeat` con el contador en la pila, `switch` con `dup` + `bt`, funciones como entradas hijas), pero cubre solo lo
que hace falta para los ejemplos.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))

from rmview import gml  # noqa: E402
from rmview.gmcode import (ADD, AND, B, BF, BREAK, BT, CALL, CMP, CONV, DIV, DUP, EXIT, MOD, MUL, NEG, NOT, OR,  # noqa: E402
                           POP, POPENV, POPZ, PUSH, PUSHENV, PUSHGLB, PUSHI, PUSHLOC, REF_TYPES_2024, REM, RET, SUB,
                           T_BOOL, T_DOUBLE, T_INT, T_SHORT, T_STR, T_VAR, V_ARRAY, V_NORMAL, V_STACKTOP, XOR)

CONSTANTS = {"vk_left": 37, "vk_up": 38, "vk_right": 39, "vk_down": 40, "vk_shift": 16, "vk_enter": 13,
             "vk_space": 32, "c_white": 16777215, "c_black": 0, "noone": -4}
BINARY = {"+": ADD, "-": SUB, "*": MUL, "/": DIV, "div": REM, "mod": MOD, "&": AND, "|": OR, "^": XOR}
COMPARE = {"<": 1, "<=": 2, "==": 3, "!=": 4, ">=": 5, ">": 6}
REF_NUMBER = {kind: n for n, kind in REF_TYPES_2024.items()}


class CompileError(Exception):
    pass


class _Blob:
    """El bytecode de una entrada (o de un script y sus funciones), con saltos y usos por resolver."""

    def __init__(self) -> None:
        self.b = bytearray()
        self.labels: dict[object, int] = {}
        self.fix: list[tuple[int, int, object]] = []
        self.uses: list[tuple[str, str, int, int]] = []  # (v|f, nombre, offset de la instrucción, tipo de ref)

    def word(self, op: int, t1: int = 0, t2: int = 0, low: int = 0) -> None:
        self.b += struct.pack("<I", (op << 24) | (t2 << 20) | (t1 << 16) | (low & 0xFFFF))

    def jump(self, op: int, label: object) -> None:
        self.fix.append((len(self.b), op, label))
        self.b += b"\0\0\0\0"

    def place(self, label: object) -> None:
        self.labels[label] = len(self.b)

    def finish(self) -> None:
        for pos, op, label in self.fix:
            off = (self.labels[label] - pos) // 4
            struct.pack_into("<I", self.b, pos, (op << 24) | (off & 0x7FFFFF))


class Program:
    """Varias entradas de código. `strings(text)` devuelve el índice del texto en STRG."""

    def __init__(self, assets: dict[str, list[str]], strings) -> None:
        self.assets = {name: (kind, i) for kind, names in assets.items() for i, name in enumerate(names)}
        self.strings = strings
        self.blobs: list[_Blob] = []
        self.entries: list[tuple[str, int, int, int, int]] = []  # (nombre, blob, offset, argumentos, locales)
        self.scripts: set[str] = set()

    # --- entrada pública
    def add(self, name: str, source: str) -> None:
        code, errors = gml.parse(source)
        if errors:
            raise CompileError(f"{name}: {errors[0]}")
        blob = _Blob()
        self.blobs.append(blob)
        index = len(self.entries)
        self.entries.append((name, len(self.blobs) - 1, 0, 0, 0))
        f = _Func(self, blob, [])
        for st in code.body:
            if isinstance(st, gml.Function) and st.name:
                f.function(st)
            else:
                f.stmt(st)
        blob.word(EXIT, T_INT)
        blob.finish()
        self.entries[index] = (name, len(self.blobs) - 1, 0, 0, len(f.locals))

    def write(self, w) -> None:
        """Escribe CODE, VARI y FUNC en el `Writer` de build_gm_demo (posiciones absolutas)."""
        with w.chunk("CODE"):
            w.ptr_list([("code", i) for i in range(len(self.entries))])
            starts = []
            for blob in self.blobs:
                w.align(4)
                starts.append(len(w.buf))
                w.buf += blob.b
            for i, (name, bi, off, args, locs) in enumerate(self.entries):
                w.mark(("code", i))
                w.s(name)
                w.u32(len(self.blobs[bi].b))
                w.u16(locs)
                w.u16(args)
                here = len(w.buf)
                w.i32(starts[bi] - here)
                w.u32(off)
                w.u32(0)
        uses: dict[tuple[str, str], list[tuple[int, int]]] = {}
        for bi, blob in enumerate(self.blobs):
            for kind, name, pos, ref in blob.uses:
                uses.setdefault((kind, name), []).append((starts[bi] + pos, ref))
        for (kind, name), occ in uses.items():
            occ.sort()
            for k, (addr, ref) in enumerate(occ):
                nxt = occ[k + 1][0] - addr if k + 1 < len(occ) else 0
                struct.pack_into("<I", w.buf, addr + 4, (ref << 24) | nxt)
        variables = [(n, o) for (k, n), o in uses.items() if k == "v"]
        functions = [(n, o) for (k, n), o in uses.items() if k == "f"]
        with w.chunk("VARI"):
            w.u32(len(variables))
            w.u32(len(variables))
            w.u32(8)
            for i, (name, occ) in enumerate(variables):
                w.s(name)
                w.i32(-1)
                w.i32(i)
                w.u32(len(occ))
                w.u32(occ[0][0])  # en VARI, la dirección de la instrucción
        with w.chunk("FUNC"):
            w.u32(len(functions))
            for name, occ in functions:
                w.s(name)
                w.u32(len(occ))
                w.u32(occ[0][0] + 4)  # en FUNC, la del operando
            w.u32(0)  # tabla de nombres de locales (vacía)


class _Func:
    def __init__(self, prog: Program, blob: _Blob, params: list[str]):
        self.p = prog
        self.blob = blob
        self.params = {name: i for i, name in enumerate(params)}
        self.locals: set[str] = set()
        self.loops: list[tuple[object, object]] = []  # (break, continue)

    # --- piezas
    def var(self, op: int, name: str, inst: int, ref: int = V_NORMAL, store: bool = False) -> None:
        b = self.blob
        b.uses.append(("v", name, len(b.b), ref))
        if store:
            b.word(POP, T_VAR, T_VAR, inst)
        else:
            b.word(op, T_VAR, 0, inst)
        b.b += b"\0\0\0\0"

    def call(self, name: str, argc: int) -> None:
        b = self.blob
        b.uses.append(("f", name, len(b.b), 0))
        b.word(CALL, T_INT, 0, argc)
        b.b += b"\0\0\0\0"

    def scope(self, name: str) -> tuple[int, int, str]:
        """(opcode de lectura, instancia, nombre real) de una variable suelta."""
        if name in self.params:
            return PUSH, -15, f"argument{self.params[name]}"
        if name in self.locals:
            return PUSHLOC, -7, name
        return PUSH, -1, name

    # --- expresiones
    def expr(self, e: gml.Node) -> None:
        b = self.blob
        if isinstance(e, gml.Const):
            if e.kind == "string":
                b.word(PUSH, T_STR)
                b.b += struct.pack("<I", self.p.strings(e.value))
            elif e.kind == "bool":
                b.word(PUSHI, T_SHORT, 0, int(e.value))
                b.word(CONV, T_SHORT, T_BOOL)
            elif isinstance(e.value, int) and -32768 <= e.value < 32768:
                b.word(PUSHI, T_SHORT, 0, e.value)
            elif isinstance(e.value, int):
                b.word(PUSH, T_INT)
                b.b += struct.pack("<i", e.value)
            elif isinstance(e.value, float):
                b.word(PUSH, T_DOUBLE)
                b.b += struct.pack("<d", e.value)
            else:
                raise CompileError(f"constante no soportada: {e}")
        elif isinstance(e, gml.Name):
            if e.name in CONSTANTS:
                self.expr(gml.Const(CONSTANTS[e.name]))
            elif e.name in self.p.assets:
                kind, idx = self.p.assets[e.name]
                b.word(BREAK, T_INT, 0, -11)
                b.b += struct.pack("<i", (REF_NUMBER[kind] << 24) | idx)
            else:
                op, inst, name = self.scope(e.name)
                self.var(op, name, inst)
        elif isinstance(e, gml.Field):
            if isinstance(e.obj, gml.Name) and e.obj.name == "global":
                self.var(PUSHGLB, e.name, -5)
            elif isinstance(e.obj, gml.Name) and e.obj.name == "other":
                self.var(PUSH, e.name, -2)
            else:
                self.expr(e.obj)
                b.word(PUSHI, T_SHORT, 0, -9)
                self.var(PUSH, e.name, 0, V_STACKTOP)
        elif isinstance(e, gml.Index):
            op, inst, name = self.array(e)
            self.expr(e.index[0])
            self.var(op, name, inst, V_ARRAY)
        elif isinstance(e, gml.Call) and isinstance(e.func, gml.Name):
            for a in reversed(e.args):
                self.expr(a)
            name = e.func.name
            self.call(f"gml_Script_{name}" if name in self.p.scripts else name, len(e.args))
        elif isinstance(e, gml.ArrayLit):
            for a in reversed(e.items):
                self.expr(a)
            self.call("@@NewGMLArray@@", len(e.items))
        elif isinstance(e, gml.Unary) and e.op in ("-", "!"):
            self.expr(e.expr)
            b.word(NEG if e.op == "-" else NOT, T_VAR if e.op == "-" else T_BOOL)
        elif isinstance(e, gml.Binary) and e.op in ("&&", "||"):
            short, end = object(), object()
            self.expr(e.left)
            b.jump(BF if e.op == "&&" else BT, short)
            self.expr(e.right)
            b.jump(B, end)
            b.place(short)
            b.word(PUSHI, T_SHORT, 0, 0 if e.op == "&&" else 1)
            b.place(end)
        elif isinstance(e, gml.Binary) and e.op in COMPARE:
            self.expr(e.left)
            self.expr(e.right)
            b.word(CMP, T_VAR, T_VAR, COMPARE[e.op] << 8)
        elif isinstance(e, gml.Binary) and e.op in BINARY:
            self.expr(e.left)
            self.expr(e.right)
            b.word(BINARY[e.op], T_VAR, T_VAR)
        elif isinstance(e, gml.Ternary):
            other, end = object(), object()
            self.expr(e.cond)
            b.jump(BF, other)
            self.expr(e.then)
            b.jump(B, end)
            b.place(other)
            self.expr(e.other)
            b.place(end)
        else:
            raise CompileError(f"expresión no soportada: {gml.fmt_expr(e)}")

    def array(self, e: gml.Index) -> tuple[int, int, str]:
        """Empuja la instancia de un arreglo y devuelve (opcode, instancia, nombre)."""
        target = e.obj
        if isinstance(target, gml.Field) and isinstance(target.obj, gml.Name) and target.obj.name == "global":
            inst, op, name = -5, PUSHGLB, target.name
        elif isinstance(target, gml.Name):
            op, inst, name = self.scope(target.name)
        else:
            raise CompileError("arreglo no soportado")
        self.blob.word(PUSHI, T_SHORT, 0, inst)
        return op, inst, name

    def store(self, target: gml.Node) -> None:
        b = self.blob
        if isinstance(target, gml.Name):
            _, inst, name = self.scope(target.name)
            self.var(POP, name, inst, store=True)
        elif isinstance(target, gml.Field):
            if isinstance(target.obj, gml.Name) and target.obj.name in ("global", "other"):
                self.var(POP, target.name, -5 if target.obj.name == "global" else -2, store=True)
            else:
                self.expr(target.obj)
                b.word(PUSHI, T_SHORT, 0, -9)
                self.var(POP, target.name, 0, V_STACKTOP, store=True)
        elif isinstance(target, gml.Index):
            _, inst, name = self.array(target)
            self.expr(target.index[0])
            self.var(POP, name, inst, V_ARRAY, store=True)
        else:
            raise CompileError("asignación no soportada")

    # --- sentencias
    def stmts(self, block: gml.Node) -> None:
        for st in (block.body if isinstance(block, gml.Block) else [block]):
            self.stmt(st)

    def stmt(self, s: gml.Node) -> None:
        b = self.blob
        if isinstance(s, gml.VarDecl):
            for name, value in s.items:
                self.locals.add(name)
                if value is not None:
                    self.expr(value)
                    self.store(gml.Name(name))
        elif isinstance(s, gml.Assign):
            if s.op == "=":
                self.expr(s.value)
            else:
                self.expr(s.target)
                self.expr(s.value)
                b.word(BINARY[s.op[:-1]], T_VAR, T_VAR)
            self.store(s.target)
        elif isinstance(s, gml.ExprStmt) and isinstance(s.expr, gml.Unary) and s.expr.op in ("++post", "--post"):
            self.expr(s.expr.expr)
            b.word(PUSH, T_SHORT, 0, 1)
            b.word(ADD if s.expr.op == "++post" else SUB, T_INT, T_VAR)
            self.store(s.expr.expr)
        elif isinstance(s, gml.ExprStmt):
            self.expr(s.expr)
            b.word(POPZ, T_VAR)
        elif isinstance(s, gml.If):
            other, end = object(), object()
            self.expr(s.cond)
            b.jump(BF, other)
            self.stmts(s.then)
            if s.other is not None:
                b.jump(B, end)
            b.place(other)
            if s.other is not None:
                self.stmts(s.other)
                b.place(end)
        elif isinstance(s, gml.Loop):
            self.loop(s)
        elif isinstance(s, gml.Switch):
            end = object()
            self.expr(s.expr)
            labels = [object() for _ in s.cases]
            default = None
            for (value, _), lb in zip(s.cases, labels):
                if value is None:
                    default = lb
                    continue
                b.word(DUP, T_VAR, 0, 0)
                self.expr(value)
                b.word(CMP, T_VAR, T_VAR, COMPARE["=="] << 8)
                b.jump(BT, lb)
            b.jump(B, default or end)
            self.loops.append((end, self.loops[-1][1] if self.loops else None))
            for (_, body), lb in zip(s.cases, labels):
                b.place(lb)
                for st in body:
                    self.stmt(st)
            self.loops.pop()
            b.place(end)
            b.word(POPZ, T_VAR)
        elif isinstance(s, gml.Jump):
            if s.kind == "return":
                self.expr(s.value)
                b.word(RET, T_VAR)
            elif s.kind == "exit":
                b.word(EXIT, T_INT)
            elif s.kind in ("break", "continue"):
                brk, cont = self.loops[-1]
                b.jump(B, brk if s.kind == "break" else cont)
            else:
                raise CompileError(f"{s.kind} no soportado")
        elif isinstance(s, gml.Block):
            self.stmts(s)
        else:
            raise CompileError(f"sentencia no soportada: {type(s).__name__}")

    def loop(self, s: gml.Loop) -> None:
        b = self.blob
        head, end, step = object(), object(), object()
        if s.kind == "while" or s.kind == "for":
            if s.init is not None:
                self.stmt(s.init)
            b.place(head)
            self.expr(s.cond)
            b.jump(BF, end)
            self.loops.append((end, step if s.kind == "for" else head))
            self.stmts(s.body)
            self.loops.pop()
            b.place(step)
            if s.step is not None:
                self.stmt(s.step)
            b.jump(B, head)
            b.place(end)
        elif s.kind == "do":
            b.place(head)
            self.loops.append((end, step))
            self.stmts(s.body)
            self.loops.pop()
            b.place(step)
            self.expr(s.cond)
            b.jump(BF, head)
            b.place(end)
        elif s.kind == "repeat":
            self.expr(s.cond)
            b.word(CONV, T_VAR, T_INT)
            b.word(DUP, T_INT, 0, 0)
            b.word(PUSH, T_INT)
            b.b += struct.pack("<i", 0)
            b.word(CMP, T_INT, T_INT, COMPARE["<="] << 8)
            b.jump(BT, end)
            b.place(head)
            self.loops.append((end, step))
            self.stmts(s.body)
            self.loops.pop()
            b.place(step)
            b.word(PUSHI, T_SHORT, 0, 1)
            b.word(SUB, T_INT, T_INT)
            b.word(DUP, T_INT, 0, 0)
            b.word(CONV, T_INT, T_BOOL)
            b.jump(BT, head)
            b.place(end)
            b.word(POPZ, T_INT)
        elif s.kind == "with":
            self.expr(s.cond)
            pop = object()
            b.jump(PUSHENV, pop)
            b.place(head)
            self.loops.append((end, pop))
            self.stmts(s.body)
            self.loops.pop()
            b.place(pop)
            b.jump(POPENV, head)
            b.place(end)
        else:
            raise CompileError(f"bucle {s.kind} no soportado")

    def function(self, fn: gml.Function) -> None:
        """`function f(a) {…}` en un script: el cuerpo es una entrada hija que comparte el bytecode."""
        b = self.blob
        over = object()
        b.jump(B, over)
        start = len(b.b)
        inner = _Func(self.p, b, [p for p, _ in fn.params])
        inner.stmts(fn.body)
        b.word(EXIT, T_INT)
        b.place(over)
        self.p.entries.append((f"gml_Script_{fn.name}", len(self.p.blobs) - 1, start, len(fn.params),
                               len(inner.locals)))
        b.uses.append(("f", f"gml_Script_{fn.name}", len(b.b), 0))
        b.word(PUSH, T_INT)
        b.b += b"\0\0\0\0"
        b.word(CONV, T_INT, T_VAR)
        b.word(PUSHI, T_SHORT, 0, -1)
        b.word(CONV, T_INT, T_VAR)
        self.call("method", 2)
        b.word(PUSHI, T_SHORT, 0, -1)
        self.var(POP, fn.name, 0, V_STACKTOP, store=True)
