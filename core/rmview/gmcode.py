"""Bytecode de GameMaker (juegos compilados con la VM): desensamblador y decompilador parcial.

El `data.win` de un juego VM trae el código como bytecode en el chunk CODE; los nombres de variables y funciones
están en VARI y FUNC, y cada uso de una variable o función dentro del bytecode está enlazado en una cadena
(el operando de cada uso dice cuántos bytes hay hasta el siguiente). Los textos están en STRG.

Este módulo lee eso y reconstruye el código como nodos de `gml.py` (el mismo AST que el código fuente):

1. Simulación de pila: cada instrucción apila o desapila expresiones; las asignaciones, llamadas y returns se
   vuelven sentencias. Los `&&`, `||` y `?:` se reconstruyen al unir las ramas.
2. Estructuración: los saltos se convierten en `if/else`, `while`, `do/until` y `with`. Lo que no encaja en un
   patrón queda como un comentario `// salta a …`, nunca se inventa.

Soporta el bytecode 15 en adelante (GameMaker Studio 1.4.1567+ y todo GameMaker Studio 2 / 2024).
Escrito a partir de la observación de juegos compilados propios, sin código de otros proyectos.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any

from . import gml
from .gml import (Assign, Binary, Block, Call, Const, ExprStmt, Field, If, Index, Jump, Loop, Name, Node, Ternary,
                  Unary, Unknown)

# --- opcodes (bytecode 15+)
CONV, MUL, DIV, REM, MOD, ADD, SUB, AND, OR, XOR, NEG, NOT, SHL, SHR, CMP = range(0x07, 0x16)
POP, PUSHI, DUP, CALLV, RET, EXIT, POPZ = 0x45, 0x84, 0x86, 0x99, 0x9C, 0x9D, 0x9E
B, BT, BF, PUSHENV, POPENV = 0xB6, 0xB7, 0xB8, 0xBA, 0xBB
PUSH, PUSHLOC, PUSHGLB, PUSHBLTN, CALL, BREAK = 0xC0, 0xC1, 0xC2, 0xC3, 0xD9, 0xFF

T_DOUBLE, T_FLOAT, T_INT, T_LONG, T_BOOL, T_VAR, T_STR, T_INST, T_DELETE, T_UNDEF, T_UINT, T_SHORT = \
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15

# tamaño en bytes de cada tipo en la pila de la VM (`dup` cuenta bytes, no elementos)
SIZE = {T_DOUBLE: 8, T_FLOAT: 4, T_INT: 4, T_LONG: 8, T_BOOL: 4, T_VAR: 16, T_STR: 16, T_INST: 4, T_DELETE: 16,
        T_UNDEF: 16, T_UINT: 4, T_SHORT: 4}


def _size(e: Node) -> int:
    return getattr(e, "_size", 16)


def _take(stack: list[Node], nbytes: int, skip: int) -> int:
    """Cuántos elementos (desde arriba, salteando `skip`) ocupan `nbytes` bytes."""
    n = total = 0
    while skip + n < len(stack) and total < nbytes:
        n += 1
        total += _size(stack[-skip - n])
    return n


def _result_size(ins: "Instr") -> int | None:
    op = ins.op
    if op in (PUSH, PUSHLOC, PUSHGLB, PUSHBLTN):
        return SIZE.get(ins.t1, 16)
    if op == PUSHI or op == CMP:
        return 4
    if op == CONV:
        return SIZE.get(ins.t2, 16)
    if op in BINOPS:
        return 16 if T_VAR in (ins.t1, ins.t2) else max(SIZE.get(ins.t1, 16), SIZE.get(ins.t2, 16))
    if op in (NEG, NOT):
        return SIZE.get(ins.t1, 16)
    if op in (CALL, CALLV):
        return 16
    if op == BREAK:
        return 4 if ins.extra in (-6, -10) else 16
    return None


BINOPS = {MUL: "*", DIV: "/", REM: "div", MOD: "mod", ADD: "+", SUB: "-", AND: "&", OR: "|", XOR: "^",
          SHL: "<<", SHR: ">>"}
CMPOPS = {1: "<", 2: "<=", 3: "==", 4: "!=", 5: ">=", 6: ">"}
NEGATE = {"<": ">=", "<=": ">", "==": "!=", "!=": "==", ">=": "<", ">": "<="}

# instancias especiales
SELF, OTHER, ALL, NOONE, GLOBAL, BUILTIN, LOCAL, STACKTOP, ARG, STATIC = -1, -2, -3, -4, -5, -6, -7, -9, -15, -16
INSTANCE_NAMES = {SELF: "self", OTHER: "other", ALL: "all", NOONE: "noone", GLOBAL: "global"}

# tipos de referencia de variable (byte alto del operando)
V_ARRAY, V_STACKTOP, V_NORMAL, V_INSTANCE, V_PUSHAF, V_POPAF = 0x00, 0x80, 0xA0, 0xE0, 0x10, 0x90

# tipos de recurso de `pushref` (GameMaker 2023.8+): byte alto del operando. La numeración cambió en 2024 (desapareció
# "script"); cuál usa un juego se decide mirando cómo se usan las referencias (ver `_ref_table`).
REF_TYPES_2023 = {0: "object", 1: "sprite", 2: "sound", 3: "room", 4: "background", 5: "path", 6: "script",
                  7: "font", 8: "timeline", 10: "shader", 11: "sequence", 12: "animcurve", 13: "particle"}
REF_TYPES_2024 = {0: "object", 1: "sprite", 2: "sound", 3: "room", 4: "background", 5: "path", 6: "font",
                  7: "timeline", 8: "shader", 9: "sequence", 10: "animcurve", 11: "particle"}

# funciones del motor cuyos argumentos numéricos son recursos (posición → tipo): para mostrar `room_goto(rm_x)`
# en vez de `room_goto(3)` en juegos anteriores a `pushref`
ASSET_ARGS: dict[str, dict[int, str]] = {
    "room_goto": {0: "room"}, "room_exists": {0: "room"}, "room_get_name": {0: "room"},
    "instance_create": {2: "object"}, "instance_create_depth": {3: "object"}, "instance_create_layer": {3: "object"},
    "instance_exists": {0: "object"}, "instance_number": {0: "object"}, "instance_find": {0: "object"},
    "instance_destroy": {0: "object"}, "instance_nearest": {2: "object"}, "instance_place": {2: "object"},
    "place_meeting": {2: "object"}, "collision_rectangle": {4: "object"}, "collision_point": {2: "object"},
    "collision_circle": {3: "object"}, "collision_line": {4: "object"}, "object_get_name": {0: "object"},
    "audio_play_sound": {0: "sound"}, "audio_stop_sound": {0: "sound"}, "audio_is_playing": {0: "sound"},
    "audio_play_sound_at": {0: "sound"}, "audio_play_sound_on": {1: "sound"}, "sound_play": {0: "sound"},
    "draw_sprite": {0: "sprite"}, "draw_sprite_ext": {0: "sprite"}, "draw_sprite_part": {0: "sprite"},
    "draw_sprite_stretched": {0: "sprite"}, "draw_sprite_general": {0: "sprite"}, "sprite_get_width": {0: "sprite"},
    "sprite_get_height": {0: "sprite"}, "sprite_get_number": {0: "sprite"}, "draw_set_font": {0: "font"},
    "script_execute": {0: "script"},
}
ASSET_VARS = {"sprite_index": "sprite", "mask_index": "sprite", "object_index": "object", "room": "room"}


class BytecodeError(Exception):
    pass


@dataclass
class CodeEntry:
    name: str
    index: int
    start: int  # dirección absoluta de la primera instrucción
    end: int  # dirección absoluta del final
    locals: int = 0
    args: int = 0
    parent: int | None = None  # índice de la entrada que comparte el bytecode (funciones de 2.3)


@dataclass
class Instr:
    addr: int
    op: int
    t1: int = 0
    t2: int = 0
    extra: int = 0  # int16 bajo: instancia, cantidad de argumentos, comparación, código de break…
    value: Any = None  # operando
    ref: tuple[str, int] | None = None  # ("v", índice en VARI) o ("f", índice en FUNC)
    ref_kind: int = 0
    target: int | None = None  # destino de un salto
    size: int = 4


@dataclass
class Bytecode:
    version: int
    strings: list[str]
    variables: list[tuple[str, int]]  # (nombre, tipo de instancia)
    functions: list[str]
    entries: list[CodeEntry]
    refs: dict[int, tuple[str, int]] = field(default_factory=dict)  # dirección de instrucción → referencia
    assets: dict[str, list[str]] = field(default_factory=dict)  # tipo → nombres (para los argumentos numéricos)
    warnings: list[str] = field(default_factory=list)

    @property
    def by_name(self) -> dict[str, CodeEntry]:
        return {e.name: e for e in self.entries}


# ====================================================================== lectura
def read(r, chunks: dict[str, tuple[int, int]], version: int, assets: dict[str, list[str]] | None = None) -> Bytecode:
    """Lee CODE, VARI, FUNC y STRG. `r` es el lector de `gmwin` (`_R`)."""
    if "CODE" not in chunks or chunks["CODE"][1] < 4:
        raise BytecodeError("el juego no trae bytecode (compilado con YYC)")
    if version < 15:
        raise BytecodeError(f"bytecode {version}: todavía no se lee (solo 15 en adelante)")
    strings: list[str] = []
    if "STRG" in chunks:
        for p in r.ptr_list(chunks["STRG"][0]):
            ln = r.u32(p)
            strings.append(bytes(r.d[p + 4:p + 4 + ln]).decode("utf-8", "replace") if ln < 1 << 24 else "")

    entries = []
    blobs: dict[int, list[int]] = {}
    for i, p in enumerate(r.ptr_list(chunks["CODE"][0])):
        name = r.string(p) or f"code_{i}"
        length = r.u32(p + 4)
        blob = p + 12 + r.i32(p + 12)
        offset = r.u32(p + 16)
        e = CodeEntry(name, i, blob + offset, blob + length, r.u16(p + 8), r.u16(p + 10) & 0x7FFF)
        entries.append(e)
        blobs.setdefault(blob, []).append(i)
    # funciones de 2.3: varias entradas comparten el bytecode; la que empieza en 0 es la "dueña"
    for blob, idx in blobs.items():
        if len(idx) < 2:
            continue
        idx.sort(key=lambda k: entries[k].start)
        owner = idx[0]
        for k in idx[1:]:
            entries[k].parent = owner

    variables: list[tuple[str, int]] = []
    functions: list[str] = []
    refs: dict[int, tuple[str, int]] = {}
    if "VARI" in chunks:
        vo, vl = chunks["VARI"]
        for i in range((vl - 12) // 20):
            e = vo + 12 + 20 * i
            variables.append((r.string(e) or f"var_{i}", r.i32(e + 4)))
            _follow(r, r.u32(e + 12), r.u32(e + 16), ("v", i), refs)
    if "FUNC" in chunks:
        fo, fl = chunks["FUNC"]
        count = r.u32(fo)
        for i in range(min(count, (fl - 4) // 12)):
            e = fo + 4 + 12 * i
            functions.append(r.string(e) or f"func_{i}")
            _follow(r, r.u32(e + 4), r.u32(e + 8), ("f", i), refs, operand=True)
    return Bytecode(version, strings, variables, functions, entries, refs, assets or {})


def _follow(r, count: int, addr: int, ref: tuple[str, int], refs: dict, operand: bool = False) -> None:
    """Recorre la cadena de usos. En FUNC la dirección guardada es la del operando (la instrucción está antes)."""
    if operand and 4 <= addr < r.n and (r.u32(addr) >> 24) not in (CALL, PUSH, BREAK):
        addr -= 4
    for _ in range(min(count, 1 << 20)):
        if addr <= 0 or addr + 8 > r.n:
            return
        refs[addr] = ref
        step = r.u32(addr + 4) & 0x07FFFFFF
        if step == 0:
            return
        addr += step


def disassemble(r, bc: Bytecode, start: int, end: int) -> list[Instr]:
    out = []
    pc = start
    while pc < end:
        w = r.u32(pc)
        op = w >> 24
        ins = Instr(pc, op, (w >> 16) & 0xF, (w >> 20) & 0xF, w & 0xFFFF)
        if op in (B, BT, BF, PUSHENV, POPENV):
            off = w & 0x7FFFFF
            if off & 0x400000:
                off -= 0x800000
            ins.target = pc + off * 4
            ins.extra = w & 0xFFFFFF
        elif op in (PUSH, PUSHLOC, PUSHGLB, PUSHBLTN):
            t = ins.t1
            if t == T_SHORT:
                ins.value = struct.unpack("<h", struct.pack("<H", w & 0xFFFF))[0]
            elif t in (T_DOUBLE, T_LONG):
                ins.value = struct.unpack_from("<d" if t == T_DOUBLE else "<q", r.d, pc + 4)[0]
                ins.size = 12
            else:
                ins.size = 8
                raw = r.u32(pc + 4)
                if t == T_VAR:
                    ins.ref_kind = raw >> 24
                    ins.value = raw
                elif t == T_STR:
                    ins.value = bc.strings[raw] if raw < len(bc.strings) else f"<texto {raw}>"
                elif t == T_FLOAT:
                    ins.value = struct.unpack_from("<f", r.d, pc + 4)[0]
                elif t in (T_INT, T_UINT, T_BOOL):
                    ins.value = r.i32(pc + 4) if t != T_UINT else raw
            ins.extra = struct.unpack("<h", struct.pack("<H", w & 0xFFFF))[0]
        elif op == PUSHI:
            ins.value = struct.unpack("<h", struct.pack("<H", w & 0xFFFF))[0]
        elif op == POP:
            ins.extra = struct.unpack("<h", struct.pack("<H", w & 0xFFFF))[0]
            if ins.t1 != T_SHORT:  # pop.e es un "swap" sin operando
                ins.size = 8
                ins.ref_kind = r.u32(pc + 4) >> 24
        elif op == CALL:
            ins.size = 8
        elif op == BREAK:
            ins.extra = struct.unpack("<h", struct.pack("<H", w & 0xFFFF))[0]
            if ins.t1 == T_INT:
                ins.size = 8
                ins.value = r.i32(pc + 4)
        elif op == CMP:
            ins.extra = (w >> 8) & 0xFF
        elif op == DUP:
            ins.extra = w & 0xFF
            ins.value = (w >> 8) & 0xFF  # "dup swap" de 2.3 cuando no es 0
        ins.ref = bc.refs.get(pc)
        out.append(ins)
        pc += ins.size
    return out


# ====================================================================== simulación de pila → sentencias con saltos
@dataclass
class _Label:
    addr: int


@dataclass
class _Goto:
    target: int
    cond: Node | None = None  # None = incondicional; si no, salta cuando `cond` es verdadera
    addr: int = 0


@dataclass
class _With:
    inst: Node
    end: int
    addr: int = 0


@dataclass
class _EndWith:
    addr: int = 0


@dataclass
class _Case:
    switch: int
    value: Node
    target: int
    addr: int = 0
    subject: Node | None = None


@dataclass
class _Repeat:
    count: Node
    start: int  # primera instrucción del cuerpo
    end: int  # salida
    addr: int = 0


class _Counter(Node):
    """El contador interno de un `repeat` (vive en la pila mientras dura el bucle)."""


@dataclass
class _SwitchEnd:
    switch: int
    addr: int = 0


def negate(e: Node) -> Node:
    if isinstance(e, Unary) and e.op == "!":
        return e.expr
    if isinstance(e, Binary) and e.op in NEGATE:
        return Binary(NEGATE[e.op], e.left, e.right, e.line)
    if isinstance(e, Const) and e.kind == "bool":
        return Const(not e.value, "bool")
    return Unary("!", e)


class Decompiler:
    def __init__(self, r, bc: Bytecode, objects: list[str] | None = None):
        self.r = r
        self.bc = bc
        self.objects = objects or bc.assets.get("object", [])
        self.cache: dict[int, tuple[Block, list[str]]] = {}
        self.ref_types = _ref_table(r, bc)
        self.children: dict[int, list[CodeEntry]] = {}
        for e in bc.entries:
            if e.parent is not None:
                self.children.setdefault(e.parent, []).append(e)

    # --- nombres
    def var_name(self, ins: Instr) -> str:
        if ins.ref and ins.ref[0] == "v" and ins.ref[1] < len(self.bc.variables):
            return self.bc.variables[ins.ref[1]][0]
        return f"var_{ins.addr:x}"

    def func_name(self, ins: Instr) -> str:
        if ins.ref and ins.ref[0] == "f" and ins.ref[1] < len(self.bc.functions):
            return self.bc.functions[ins.ref[1]]
        return f"func_{ins.addr:x}"

    def instance(self, n: int) -> Node | None:
        """Instancia como expresión (None = la propia, sin prefijo)."""
        if n in (SELF, BUILTIN, LOCAL, ARG, STATIC, STACKTOP):
            return None
        if n in INSTANCE_NAMES:
            return Name(INSTANCE_NAMES[n])
        if 0 <= n < len(self.objects):
            return Name(self.objects[n])
        return Const(n)

    def asset(self, kind: str, value: Any) -> Node | None:
        names = self.bc.assets.get(kind, [])
        if isinstance(value, (int, float)) and float(value).is_integer() and 0 <= int(value) < len(names):
            return Const(names[int(value)], "asset", kind)
        return None

    def pop_instance(self, pop) -> Node | None:
        e = pop()
        if isinstance(e, Const) and e.value == STACKTOP and e.kind == "number":
            e = pop()  # 2.3+: la instancia está debajo del marcador -9
        return self.as_instance(e)

    def as_instance(self, e: Node) -> Node | None:
        if isinstance(e, Const) and isinstance(e.value, (int, float)) and e.kind == "number":
            return self.instance(int(e.value))
        if isinstance(e, Call) and isinstance(e.func, Name) and e.func.name in ("@@This@@", "@@GetInstance@@"):
            return None if e.func.name == "@@This@@" else (e.args[0] if e.args else None)
        return e

    def var_expr(self, name: str, inst: Node | None) -> Node:
        if inst is None or (isinstance(inst, Name) and inst.name == "self"):
            return Name(name)
        return Field(inst, name)

    # --- decompilación
    def decompile(self, entry: CodeEntry, _seen: frozenset = frozenset()) -> tuple[Block, list[str]]:
        """Código de una entrada. Las funciones de 2.3 que define se incluyen adentro (`function f() {…}`)."""
        if entry.index in self.cache:
            return self.cache[entry.index]
        owner = entry.parent if entry.parent is not None else entry.index
        family = self.children.get(owner, [])
        skip = {c.start for c in family if c.index != entry.index}
        instrs = disassemble(self.r, self.bc, entry.start, entry.end)
        if entry.parent is not None:  # una función de 2.3 termina donde salta el `b` que la rodea
            instrs = self._child_range(entry, instrs)
        self.declared: set[str] = set()
        items, warns = self._simulate(instrs, skip)
        body = _tidy(_Structurer(items).build())
        if family:
            funcs = {c.name[len("gml_Script_"):]: c for c in family if c.name.startswith("gml_Script_")}
            body = self._inline_functions(body, funcs, _seen | {entry.index}, warns)
        self.cache[entry.index] = (Block(body), warns)
        return self.cache[entry.index]

    def _inline_functions(self, body: list[Node], funcs: dict[str, CodeEntry], seen: frozenset,
                          warns: list[str], top: bool = True) -> list[Node]:
        """Pone adentro del código las funciones de 2.3 que tienen su propia entrada:
        `f = f` → `function f() {…}`, una función anónima → `function() {…}` y `@@NewGMLObject@@(s)` → `{a: 1}`."""

        def body_of(name: str) -> Block | None:
            child = funcs[name]
            if child.index in seen:
                return None
            inner, w = self.decompile(child, seen)
            warns.extend(w)
            return inner

        def params(name: str) -> list[tuple[str, Node | None]]:
            return [(f"argument{i}", None) for i in range(funcs[name].args)]

        def expr(e: Node) -> Node | None:
            if isinstance(e, Call) and isinstance(e.func, Name) and e.func.name == "@@NewGMLObject@@" and e.args \
                    and isinstance(e.args[0], Name) and e.args[0].name in funcs:
                name, args = e.args[0].name, e.args[1:]
                if name.startswith("___struct___"):
                    inner = body_of(name)
                    if inner is not None and all(isinstance(x, Assign) and isinstance(x.target, Name)
                                                 and x.op == "=" for x in inner.body):
                        return gml.StructLit([(x.target.name, _subst_args(x.value, args)) for x in inner.body])
                return gml.New(Name(name), args)
            if isinstance(e, Name) and e.name in funcs and e.name.startswith("anon@"):
                inner = body_of(e.name)
                if inner is not None:
                    return gml.Function(None, params(e.name), inner)
            return None

        out = []
        for st in body:
            if isinstance(st, Assign) and st.op == "=" and isinstance(st.value, Name) and st.value.name in funcs:
                target = gml.target_name(st.target) or ""
                last = target.split(".")[-1]
                if last.startswith("___struct___"):
                    continue  # el compilador guarda el "constructor" del struct: no es código del juego
                if last == st.value.name:
                    inner = body_of(st.value.name)
                    if inner is not None:
                        out.append(gml.Function(st.value.name, params(st.value.name), inner))
                        continue
            if top:  # una sola pasada por todo el árbol de la sentencia (los bloques de adentro ya van incluidos)
                _rewrite(st, expr)
            for sub in _sub_blocks(st):
                sub[:] = self._inline_functions(sub, funcs, seen, warns, top=False)
            out.append(st)
        return out

    def _child_range(self, entry: CodeEntry, instrs: list[Instr]) -> list[Instr]:
        before = self.r.u32(entry.start - 4)
        if before >> 24 == B:
            off = before & 0x7FFFFF
            if off & 0x400000:
                off -= 0x800000
            end = entry.start - 4 + off * 4
            return [i for i in instrs if i.addr < end]
        return instrs

    def _simulate(self, instrs: list[Instr], child_starts: set[int]) -> tuple[list, list[str]]:
        items: list = []
        warns: list[str] = []
        stack: list[Node] = []
        pending: dict[int, list[tuple[list[Node], tuple | None]]] = {}
        targets = {i.target for i in instrs if i.target is not None}
        path: tuple | None = None  # (condición, valor) del camino actual, para reconstruir && || ?:
        live = True
        switches: dict[int, int] = {}
        subjects: list[tuple[int, Node]] = []
        dead: set[int] = set()  # id de la expresión del switch → número de switch
        by_addr = {i.addr: k for k, i in enumerate(instrs)}
        k = 0

        def pop() -> Node:
            if stack:
                return stack.pop()
            warns.append(f"pila vacía en {ins.addr:#x}")
            return Unknown("¿?")

        while k < len(instrs):
            ins = instrs[k]
            a = ins.addr
            if a in child_starts and k and instrs[k - 1].op == B and instrs[k - 1].target in by_addr:
                # cuerpo de una función de 2.3: está en su propia entrada (se agrega al asignarla)
                tgt = instrs[k - 1].target
                k = by_addr[tgt]
                if items and isinstance(items[-1], _Goto) and items[-1].target == tgt:
                    items.pop()
                pend = pending.get(tgt)
                if pend:
                    pend.pop()
                    if not pend:
                        del pending[tgt]
                live = True
                continue
            if a in pending:
                states = pending.pop(a)
                if live:
                    states.append((stack, path))
                stack, path, first = self._merge(states)
                if first is not None:  # los saltos desde `first` eran de un && / || / ?: : no son sentencias
                    items[first:] = [it for it in items[first:] if not isinstance(it, (_Goto, _Label))]
                live = True
            elif not live:
                dead.add(a)  # inalcanzable (el compilador lo deja, p. ej. el salto al final de un switch)
                live = True
            if a in targets:
                items.append(_Label(a))
            op = ins.op
            k += 1
            if op in (PUSHI, PUSH) and ins.value == 1 and stack and isinstance(stack[-1], _Counter) \
                    and k + 2 < len(instrs) and instrs[k].op == SUB and instrs[k + 1].op == DUP:
                j = k + 2
                while j < len(instrs) and instrs[j].op == CONV:
                    j += 1
                if j < len(instrs) and instrs[j].op == BT:
                    items.append(_Goto(instrs[j].target, None, instrs[j].addr))
                    k = j + 1
                else:
                    stack.append(Const(1))
            elif op in (PUSH, PUSHLOC, PUSHGLB, PUSHBLTN):
                stack.append(self._push(ins, stack, pop))
            elif op == PUSHI:
                stack.append(Const(ins.value))
            elif op == CONV:
                if stack and ins.t2 == T_BOOL and isinstance(stack[-1], Const) and stack[-1].kind == "number" \
                        and stack[-1].value in (0, 1):
                    stack[-1] = Const(bool(stack[-1].value), "bool")
            elif op in BINOPS:
                right, left = pop(), pop()
                if op == AND and ins.t1 == T_BOOL and ins.t2 == T_BOOL:
                    stack.append(Binary("&&", left, right))
                elif op == OR and ins.t1 == T_BOOL and ins.t2 == T_BOOL:
                    stack.append(Binary("||", left, right))
                elif op == XOR and ins.t1 == T_BOOL and ins.t2 == T_BOOL:
                    stack.append(Binary("^^", left, right))
                else:
                    stack.append(Binary(BINOPS[op], left, right))
            elif op == CMP:
                right, left = pop(), pop()
                stack.append(Binary(CMPOPS.get(ins.extra, "=="), left, right))
            elif op == NEG:
                stack.append(Unary("-", pop()))
            elif op == NOT:
                stack.append(negate(pop()) if ins.t1 == T_BOOL else Unary("~", pop()))
            elif op == DUP and ins.t1 == T_INT and ins.extra == 0 and not ins.value and stack \
                    and k + 2 < len(instrs) and instrs[k].op in (PUSH, PUSHI) and instrs[k].value == 0 \
                    and instrs[k + 1].op == CMP and instrs[k + 1].extra == 2 and instrs[k + 2].op == BT:
                # repeat (n): dup; push 0; cmp <=; bt salida; cuerpo; push 1; sub; dup; conv; bt cuerpo
                count = stack.pop()
                counter = _Counter()
                counter._size = 4
                stack.append(counter)
                jump = instrs[k + 2]
                body_start = instrs[k + 3].addr if k + 3 < len(instrs) else jump.target
                items.append(_Repeat(count, body_start, jump.target, a))
                self._save(pending, jump.target, stack, None)
                k += 3
            elif op == DUP and ins.extra == 0 and not ins.value and stack and k + 2 < len(instrs) \
                    and instrs[k].op in (PUSH, PUSHI, PUSHLOC, PUSHGLB, PUSHBLTN, BREAK) \
                    and instrs[k + 1].op == CMP and instrs[k + 1].extra == 3 and instrs[k + 2].op == BT:
                subject = stack[-1]
                if id(subject) not in switches:
                    switches[id(subject)] = len(switches)
                    subjects.append((switches[id(subject)], subject))
                sid = switches[id(subject)]
                value_ins = instrs[k]
                if value_ins.op == BREAK:
                    self._break(value_ins, stack, pop, items)
                    value = stack.pop()
                elif value_ins.op == PUSHI:
                    value = Const(value_ins.value)
                else:
                    value = self._push(value_ins, stack, pop)
                jump = instrs[k + 2]
                items.append(_Case(sid, value, jump.target, jump.addr, subject))
                self._save(pending, jump.target, stack, path)
                k += 3
            elif op == DUP:
                unit = SIZE.get(ins.t1, 16)
                if ins.value:
                    # dup con swap (2.3, llamadas a métodos `a.f(x)`): los `extra` de arriba (argumentos) pasan
                    # por debajo de los ((value >> 3) & 15) que siguen (la instancia), sin copiar nada
                    top = _take(stack, ins.extra * unit, 0)
                    below = _take(stack, ((ins.value >> 3) & 15) * unit, top)
                    if top and below:
                        cut = len(stack) - top - below
                        stack[cut:] = stack[len(stack) - top:] + stack[cut:len(stack) - top]
                    continue
                n = _take(stack, (ins.extra + 1) * unit, 0)
                stack.extend(stack[-n:] if n else [])
            elif op == POP:
                if ins.t1 == T_SHORT:  # swap
                    continue
                st = self._pop(ins, stack, pop)
                if st is not None:
                    items.append(st)
            elif op == POPZ:
                e = pop()
                sid = switches.get(id(e))
                if sid is None:
                    sid = next((n for n, subj in reversed(subjects) if subj == e), None)
                if sid is not None:
                    items.append(_SwitchEnd(sid, a))
                if isinstance(e, (Call, gml.New)) or (isinstance(e, Unary) and e.op.endswith(("pre", "post"))):
                    items.append(ExprStmt(e))
            elif op == CALL:
                name = self.func_name(ins)
                args = [pop() for _ in range(ins.extra)]
                stack.append(self._call(name, args))
            elif op == CALLV:
                func = pop()
                pop()  # instancia sobre la que se llama (ya está en `func`: a.f)
                args = [pop() for _ in range(ins.extra)]
                stack.append(Call(func, args))
            elif op == RET:
                items.append(Jump("return", pop()))
                live = False
            elif op == EXIT:
                items.append(Jump("exit"))
                live = False
            elif op == B:
                self._save(pending, ins.target, stack, path)
                items.append(_Goto(ins.target, None, a))
                if a in dead:
                    items.pop()
                live = False
            elif op in (BT, BF):
                cond = pop()
                taken = op == BT
                self._save(pending, ins.target, stack, (cond, taken, len(items)))
                path = (cond, not taken, len(items))
                items.append(_Goto(ins.target, cond if taken else negate(cond), a))
            elif op == PUSHENV:
                inst = self.pop_instance(pop)
                items.append(_With(inst or Name("self"), ins.target, a))
            elif op == POPENV:
                if ins.extra == 0xF00000:  # salir de un with con break/exit
                    continue
                items.append(_EndWith(a))
            elif op == BREAK:
                self._break(ins, stack, pop, items)
            else:
                warns.append(f"instrucción desconocida {op:#x} en {a:#x}")
            size = _result_size(ins)
            if size is not None and stack and op not in (POP, POPZ):
                try:
                    stack[-1]._size = size
                except AttributeError:
                    pass
        end = instrs[-1].addr + instrs[-1].size if instrs else 0
        if end in targets:
            items.append(_Label(end))
        return items, warns

    def _save(self, pending: dict, target: int | None, stack: list[Node], path: tuple | None) -> None:
        if target is None:
            return
        pending.setdefault(target, []).append((list(stack), path))

    def _merge(self, states: list) -> tuple[list[Node], tuple | None, int | None]:
        """Une los estados que llegan a una dirección. Devuelve (pila, camino, primer salto de una expresión).

        El camino es (condición, valor, índice del salto): "se llegó acá porque `condición` es `valor`".
        Varias ramas con la misma pila y el mismo valor se combinan (`a && b && c` salta 3 veces al mismo lugar);
        dos ramas cuya pila difiere solo arriba son un `?:`, `&&` o `||` que deja un valor.
        """
        stacks = [st for st, _ in states]
        paths = [p for _, p in states]
        if all(st == stacks[0] for st in stacks):
            if len(states) == 1:
                return list(stacks[0]), paths[0], None
            if all(p is not None for p in paths) and len({p[1] for p in paths}) == 1:
                ordered = sorted(paths, key=lambda p: p[2])
                truth = ordered[0][1]
                cond = ordered[0][0]
                for p in ordered[1:]:
                    cond = Binary("||" if truth else "&&", cond, p[0])
                return list(stacks[0]), (cond, truth, ordered[0][2]), None
            return list(stacks[0]), None, None
        if len(states) == 2 and len(stacks[0]) == len(stacks[1]) and stacks[0] \
                and stacks[0][:-1] == stacks[1][:-1] and any(paths):
            (s1, p1), (s2, p2) = states
            p = min((x for x in (p1, p2) if x), key=lambda x: x[2])
            mine = s1 if p is p1 else s2
            theirs = s2 if p is p1 else s1
            yes, no = (mine[-1], theirs[-1]) if p[1] else (theirs[-1], mine[-1])
            first = min(x[2] for x in (p1, p2) if x)
            return s1[:-1] + [_ternary(p[0], yes, no)], None, first
        groups: list[list[list[Node]]] = []
        for st in stacks:  # ramas que no coinciden: gana la pila que trae la mayoría
            for g in groups:
                if g[0] == st:
                    g.append(st)
                    break
            else:
                groups.append([st])
        best = max(groups, key=lambda g: (len(g), len(g[0])))
        return list(best[0]), None, None

    def _push(self, ins: Instr, stack: list[Node], pop) -> Node:
        t = ins.t1
        if t == T_VAR:
            name = self.var_name(ins)
            kind = ins.ref_kind & 0xF8
            if kind in (V_ARRAY, V_PUSHAF, V_POPAF):
                idx = pop()
                return Index(self.var_expr(name, self.pop_instance(pop)), [idx])
            if kind == V_STACKTOP or ins.extra == STACKTOP:
                return self.var_expr(name, self.pop_instance(pop))
            return self.var_expr(name, self.instance(ins.extra))
        if t == T_STR:
            return Const(ins.value, "string")
        if t == T_BOOL:
            return Const(bool(ins.value), "bool")
        if t == T_INT and ins.ref and ins.ref[0] == "f":  # referencia a una función (método de 2.3)
            name = self.func_name(ins)
            return Name(name[len("gml_Script_"):] if name.startswith("gml_Script_") else name)
        if t == T_SHORT or t in (T_INT, T_LONG, T_UINT):
            return Const(ins.value)
        if isinstance(ins.value, float):
            return Const(ins.value)
        return Const(ins.value)

    def _pop(self, ins: Instr, stack: list[Node], pop) -> Node | None:
        name = self.var_name(ins)
        kind = ins.ref_kind & 0xF8
        value_first = ins.t1 == T_INT  # pop.i.v: el valor está arriba de la pila (asignación compuesta)
        if kind in (V_ARRAY, V_POPAF, V_PUSHAF):
            if value_first:
                value = pop()
                idx = pop()
                inst = self.pop_instance(pop)
            else:
                idx = pop()
                inst = self.pop_instance(pop)
                value = pop()
            target: Node = Index(self.var_expr(name, inst), [idx])
        elif kind == V_STACKTOP:
            if value_first:
                value = pop()
                inst = self.pop_instance(pop)
            else:
                inst = self.pop_instance(pop)
                value = pop()
            target = self.var_expr(name, inst)
        elif ins.extra == STACKTOP:
            inst = self.pop_instance(pop)
            value = pop()
            target = self.var_expr(name, inst)
        else:
            value = pop()
            target = self.var_expr(name, self.instance(ins.extra))
        if name in ASSET_VARS:
            value = self._asset_value(ASSET_VARS[name], value)
        st = _assign(target, value)
        if ins.extra == LOCAL and isinstance(st, Assign) and st.op == "=" and name not in self.declared:
            self.declared.add(name)
            return gml.VarDecl("var", [(name, value)])
        return st

    def _asset_value(self, kind: str, value: Node) -> Node:
        if isinstance(value, Const) and value.kind == "number":
            return self.asset(kind, value.value) or value
        return value

    def _call(self, name: str, args: list[Node]) -> Node:
        if name == "@@NewGMLArray@@":
            return gml.ArrayLit(args)
        if name in ("@@This@@",):
            return Name("self")
        if name == "@@Other@@":
            return Name("other")
        if name == "@@Global@@":
            return Name("global")
        if name == "@@GetInstance@@" and args:
            return args[0]
        if name == "method" and len(args) == 2:
            return args[1]
        if name.startswith("gml_Script_"):
            name = name[len("gml_Script_"):]
        kinds = ASSET_ARGS.get(name)
        if kinds:
            args = [self._asset_value(kinds[i], a) if i in kinds else a for i, a in enumerate(args)]
        return Call(Name(name), args)

    def _break(self, ins: Instr, stack: list[Node], pop, items: list) -> None:
        code = ins.extra
        if code == -11:  # pushref: referencia a un recurso
            v = ins.value or 0
            kind = self.ref_types.get((v >> 24) & 0xFF)
            node = self.asset(kind, v & 0xFFFFFF) if kind else None
            stack.append(node or Const(v & 0xFFFFFF))
        elif code in (-2, -4):  # pushaf / pushac: a[i][j]
            idx = pop()
            arr = pop()
            stack.append(Index(arr, [idx]))
        elif code == -3:  # popaf
            idx = pop()
            arr = pop()
            value = pop()
            items.append(Assign(Index(arr, [idx]), "=", value))
        elif code == -6:  # isstaticok: el bloque `static` ya se ejecutó
            stack.append(Const(False, "bool"))
        elif code == -10:  # chknullish
            if stack:
                stack.append(Call(Name("is_undefined"), [stack[-1]]))
        elif code == -5:  # setowner
            pop()
        # -1 chkindex, -7 setstatic, -8 savearef, -9 restorearef: no cambian lo que hace el código


def _ref_table(r, bc: Bytecode, limit: int = 3000) -> dict[int, str]:
    """Qué numeración de `pushref` usa el juego: se cuenta, en las primeras entradas, a qué función o variable va
    cada referencia (`draw_set_font(<ref>)` dice que ese número es una fuente) y gana la tabla que más coincide."""
    votes = {id(REF_TYPES_2023): 0, id(REF_TYPES_2024): 0}
    funcs = bc.functions
    for e in bc.entries[:limit]:
        if e.parent is not None:
            continue
        try:
            ins = disassemble(r, bc, e.start, e.end)
        except (struct.error, IndexError):
            continue
        for k, i in enumerate(ins):
            if i.op != BREAK or i.extra != -11 or i.value is None:
                continue
            t = (i.value >> 24) & 0xFF
            for j in ins[k + 1:k + 3]:
                kind = None
                if j.op == CALL and j.ref and j.ref[1] < len(funcs):
                    kinds = ASSET_ARGS.get(funcs[j.ref[1]], {})
                    kind = kinds.get(j.extra - 1) if j.extra else None
                elif j.op == POP and j.ref and j.ref[1] < len(bc.variables):
                    kind = ASSET_VARS.get(bc.variables[j.ref[1]][0])
                if kind:
                    for table in (REF_TYPES_2023, REF_TYPES_2024):
                        if table.get(t) == kind:
                            votes[id(table)] += 1
                    break
    return REF_TYPES_2024 if votes[id(REF_TYPES_2024)] > votes[id(REF_TYPES_2023)] else REF_TYPES_2023


def _ternary(cond: Node, yes: Node, no: Node) -> Node:
    if isinstance(no, Const) and no.kind in ("bool", "number") and no.value in (False, 0) and no.value is not None \
            and not (isinstance(no.value, (int, float)) and no.value != 0):
        return Binary("&&", cond, yes)
    if isinstance(yes, Const) and yes.kind in ("bool", "number") and yes.value in (True, 1):
        return Binary("||", cond, no)
    return Ternary(cond, yes, no)


def _assign(target: Node, value: Node) -> Node:
    """`x = x + 1` → `x += 1`."""
    if isinstance(value, Binary) and value.op in ("+", "-", "*", "/", "|", "&", "^") and value.left == target:
        if value.op in ("+", "-") and isinstance(value.right, Const) and value.right.value == 1:
            return ExprStmt(Unary(value.op * 2 + "post", target))
        return Assign(target, value.op + "=", value.right)
    return Assign(target, "=", value)


# ====================================================================== estructuración
class _Structurer:
    """Lista de sentencias con etiquetas y saltos → if/else, while, do/until, with."""

    def __init__(self, items: list):
        self.items = items
        self.pos = {it.addr: k for k, it in enumerate(items) if isinstance(it, _Label)}

    def build(self) -> list[Node]:
        return self.block(0, len(self.items), None)

    def label_index(self, addr: int, lo: int, hi: int) -> int | None:
        k = self.pos.get(addr)
        if k is None:
            return None
        return k if lo <= k <= hi else None

    def block(self, lo: int, hi: int, loop: tuple[int, int] | None) -> list[Node]:
        """`loop` = (dirección de continue, dirección de salida) del bucle que encierra esta parte."""
        out: list[Node] = []
        k = lo
        items = self.items
        while k < hi:
            it = items[k]
            if isinstance(it, _Label):
                back = self._back_jump(it.addr, k, hi)
                if back is not None:
                    node, k = self._loop(k, back, hi, loop)
                    if node.kind == "for" and out and isinstance(out[-1], (Assign, gml.VarDecl)):
                        names = {gml.target_name(x) for x in gml.walk(node.step) if isinstance(x, (Name, Field))}
                        prev = out[-1]
                        prev_name = prev.items[0][0] if isinstance(prev, gml.VarDecl) else gml.target_name(prev.target)
                        if prev_name in names:
                            node.init = out.pop()
                    out.append(node)
                    continue
                k += 1
                continue
            if isinstance(it, _Goto):
                nxt = k + 1
                while nxt < hi and isinstance(items[nxt], _Label):
                    nxt += 1
                if any(items[x].addr == it.target for x in range(k + 1, nxt)) and it.cond is None:
                    k += 1  # salto a la sentencia siguiente: no hace nada
                    continue
                if it.cond is not None and it.target > it.addr:
                    end = self.label_index(it.target, k, hi)
                    if end is not None:
                        node, k = self._if(k, end, hi, loop)
                        out.append(node)
                        continue
                out.append(self._jump(it, loop))
                k += 1
                continue
            if isinstance(it, _With):
                end = k + 1
                depth = 1
                while end < hi:
                    if isinstance(items[end], _With):
                        depth += 1
                    elif isinstance(items[end], _EndWith):
                        depth -= 1
                        if depth == 0:
                            break
                    end += 1
                # popenv; b fuera; [popenv especial: adonde salta un `break` dentro del with]; fuera:
                brk = -1
                nxt = end + 1
                if nxt + 1 < hi and isinstance(items[nxt], _Goto) and items[nxt].cond is None \
                        and isinstance(items[nxt + 1], _Label) and items[nxt + 1].addr < items[nxt].target:
                    brk = items[nxt + 1].addr
                    nxt += 1
                cont = items[end - 1].addr if end - 1 > k and isinstance(items[end - 1], _Label) else -1
                body = self.block(k + 1, end, (cont, brk))
                out.append(Loop("with", it.inst, Block(body)))
                k = nxt
                continue
            if isinstance(it, _Repeat):
                end = self.label_index(it.end, k, hi)
                start = self.label_index(it.start, k, hi)
                back = self._back_jump(it.start, k, end) if end is not None and start is not None else None
                if back is not None:
                    step = self._step_label(start, back)
                    cont = items[step].addr if step is not None and not self.block(step, back, loop) else it.start
                    body = self.block(start + 1, back, (cont, it.end))
                    out.append(Loop("repeat", it.count, Block(body)))
                    k = back + 1
                    continue
                out.append(Unknown(f"repeat ({gml.fmt_expr(it.count)}) sin estructura"))
                k += 1
                continue
            if isinstance(it, _Case):
                node, nk = self._switch(k, hi, loop)
                if node is not None:
                    out.append(node)
                    k = nk
                    continue
                out.append(Unknown(f"caso {gml.fmt_expr(it.value)} salta a {it.target:#x}"))
                k += 1
                continue
            if isinstance(it, (_EndWith, _SwitchEnd)):
                k += 1
                continue
            out.append(it)
            k += 1
        return out

    def _switch(self, k: int, hi: int, loop) -> tuple[Node | None, int]:
        items = self.items
        sid = items[k].switch
        cases = []
        j = k
        while j < hi and isinstance(items[j], _Case) and items[j].switch == sid:
            cases.append(items[j])
            j += 1
        default = items[j] if j < hi and isinstance(items[j], _Goto) and items[j].cond is None else None
        end = None
        for m in range(j, hi):
            if isinstance(items[m], _SwitchEnd) and items[m].switch == sid:
                end = m
        if default is None or end is None:
            return None, k
        end_addr = items[end - 1].addr if isinstance(items[end - 1], _Label) else -1
        targets = sorted({c.target for c in cases} | ({default.target} if default.target != end_addr else set()))
        starts = []
        for t in targets:
            idx = self.label_index(t, j, end)
            if idx is None:
                return None, k
            starts.append((idx, t))
        starts.sort()
        ctx = (loop[0] if loop else -1, end_addr)
        out_cases: list[tuple[Node | None, list[Node]]] = []
        for n, (idx, t) in enumerate(starts):
            stop = starts[n + 1][0] if n + 1 < len(starts) else end
            values = [c.value for c in cases if c.target == t]
            body = self.block(idx, stop, ctx)
            labels: list[Node | None] = list(values)
            if t == default.target:
                labels.append(None)
            for v in labels[:-1]:
                out_cases.append((v, []))
            out_cases.append((labels[-1], body))
        return gml.Switch(cases[0].subject or Name("¿?"), out_cases), end + 1

    def _back_jump(self, addr: int, lo: int, hi: int) -> int | None:
        last = None
        for j in range(lo + 1, hi):
            it = self.items[j]
            if isinstance(it, _Goto) and it.target == addr:
                last = j
        return last

    def _step_label(self, lo: int, back: int) -> int | None:
        """Etiqueta del "paso" de un bucle (adonde salta `continue`): la última del cuerpo a la que se salta desde
        adentro y después de la cual solo hay sentencias simples."""
        items = self.items
        for m in range(back - 1, lo, -1):
            it = items[m]
            if isinstance(it, _Label):
                if any(isinstance(items[x], _Goto) and items[x].target == it.addr for x in range(lo, m)):
                    return m
                continue
            if isinstance(it, (_Goto, _With, _EndWith, _Case, _SwitchEnd)):
                return None
        return None

    def _loop(self, k: int, back: int, hi: int, outer) -> tuple[Node, int]:
        items = self.items
        head = items[k].addr
        jump = items[back]
        exit_addr = items[back + 1].addr if back + 1 < len(items) and isinstance(items[back + 1], _Label) else -1
        if jump.cond is None:
            # while: Label; if (!cond) goto salida; cuerpo; goto Label; salida:
            first = items[k + 1] if k + 1 < back else None
            if isinstance(first, _Goto) and first.cond is not None and first.target == exit_addr:
                cond = negate(first.cond)
                lo = k + 2
            else:
                cond = Const(True, "bool")
                lo = k + 1
            m = self._step_label(lo, back)
            if m is not None:
                step = self.block(m, back, outer)
                body = self.block(lo, m, (items[m].addr, exit_addr))
                if not step:
                    return Loop("while", cond, Block(body)), back + 1
                if len(step) == 1:
                    return Loop("for", cond, Block(body), None, step[0]), back + 1
            body = self.block(lo, back, (head, exit_addr))
            return Loop("while", cond, Block(body)), back + 1
        # do { } until: Label; cuerpo; if (cond) goto Label
        m = self._step_label(k + 1, back)
        cont = items[m].addr if m is not None and not self.block(m, back, outer) else head
        body = self.block(k + 1, back, (cont, exit_addr))
        return Loop("do", negate(jump.cond), Block(body)), back + 1

    def _if(self, k: int, end: int, hi: int, loop) -> tuple[Node, int]:
        items = self.items
        cond = negate(items[k].cond)  # el salto se hace cuando NO se cumple
        while k + 1 < end and isinstance(items[k + 1], _Goto) and items[k + 1].cond is not None \
                and items[k + 1].target == items[k].target:
            k += 1
            cond = Binary("&&", cond, negate(items[k].cond))
        last = items[end - 1] if end - 1 > k else None
        if isinstance(last, _Goto) and last.cond is None and last.target > items[end].addr:
            stop = self.label_index(last.target, end, hi)
            is_loop_jump = loop is not None and last.target in loop
            if stop is not None and not is_loop_jump:
                then = self.block(k + 1, end - 1, loop)
                other = self.block(end, stop, loop)
                return If(cond, Block(then), Block(other) if other else None), stop
        return If(cond, Block(self.block(k + 1, end, loop))), end

    def _jump(self, it: _Goto, loop) -> Node:
        kind = None
        if loop is not None:
            if it.target == loop[1]:
                kind = "break"
            elif it.target == loop[0]:
                kind = "continue"
        if kind and it.cond is None:
            return Jump(kind)
        if kind:
            return If(it.cond, Block([Jump(kind)]))
        if it.cond is None:
            return Unknown(f"salta a {it.target:#x}")
        return Unknown(f"si ({gml.fmt_expr(it.cond)}) salta a {it.target:#x}")


def _rewrite(node: Node, fn) -> None:
    """Reemplaza, de abajo hacia arriba, cada expresión para la que `fn` devuelve algo."""
    for key, v in list(vars(node).items()):
        if key.startswith("_"):
            continue
        if isinstance(v, Node):
            _rewrite(v, fn)
            new = fn(v)
            if new is not None:
                setattr(node, key, new)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                if isinstance(x, Node):
                    _rewrite(x, fn)
                    new = fn(x)
                    if new is not None:
                        v[i] = new
                elif isinstance(x, tuple):
                    parts = list(x)
                    for j, y in enumerate(parts):
                        if isinstance(y, Node):
                            _rewrite(y, fn)
                            new = fn(y)
                            if new is not None:
                                parts[j] = new
                    v[i] = tuple(parts)


def _subst_args(e: Node, args: list[Node]) -> Node:
    if isinstance(e, Name) and e.name.startswith("argument") and e.name[8:].isdigit() and int(e.name[8:]) < len(args):
        return args[int(e.name[8:])]
    return e


TEMP = "$$$$temp$$$$"


def _tidy(body: list[Node]) -> list[Node]:
    """Quita el `exit` final que agrega el compilador y deshace `var $$$$temp$$$$ = x; return $$$$temp$$$$`."""
    _untemp(body)
    _untry(body)
    while body and isinstance(body[-1], Jump) and body[-1].kind == "exit" and body[-1].value is None:
        body.pop()
    return body


def _is_call(st: Node, name: str) -> bool:
    return isinstance(st, ExprStmt) and isinstance(st.expr, Call) and isinstance(st.expr.func, Name) \
        and st.expr.func.name == name


def _untry(body: list[Node]) -> None:
    """`@@try_hook@@ … @@finish_catch@@ … @@try_unhook@@` → try { } catch (e) { }."""
    for st in body:
        for sub in _sub_blocks(st):
            _untry(sub)
    k = 0
    while k < len(body):
        if not _is_call(body[k], "@@try_hook@@"):
            k += 1
            continue
        j = k + 1
        while j < len(body) and not _is_call(body[j], "@@try_unhook@@"):
            j += 1
        if j >= len(body):
            k += 1
            continue
        protected = body[k + 1:j]
        var = None
        while protected and isinstance(protected[-1], (Unknown, Jump)) and getattr(protected[-1], "kind", "") \
                not in ("return", "exit", "throw"):
            protected.pop()  # el salto que pasa por encima del catch
        if protected and isinstance(protected[-1], gml.VarDecl) and len(protected[-1].items) == 1:
            var = protected.pop().items[0][0]  # var e = <excepción>
        elif protected and isinstance(protected[-1], Assign) and isinstance(protected[-1].target, Name):
            var = protected.pop().target.name
        while protected and isinstance(protected[-1], (Unknown, Jump)) and getattr(protected[-1], "kind", "") \
                not in ("return", "exit", "throw"):
            protected.pop()
        f = j + 1
        while f < len(body) and not _is_call(body[f], "@@finish_catch@@"):
            f += 1
        handler = body[j + 1:f] if f < len(body) else []
        end = f + 1
        while end < len(body) and isinstance(body[end], (Unknown, Jump)) and getattr(body[end], "kind", "") \
                not in ("return", "exit", "throw"):
            end += 1
        if end < len(body) and _is_call(body[end], "@@try_unhook@@"):
            end += 1
        if f >= len(body):
            k += 1
            continue
        body[k:end] = [gml.Try(Block(protected), var, Block(handler))]
        k += 1


def _untemp(body: list[Node]) -> None:
    k = 0
    while k < len(body):
        st = body[k]
        nxt = body[k + 1] if k + 1 < len(body) else None
        value = None
        if isinstance(st, gml.VarDecl) and len(st.items) == 1 and st.items[0][0] == TEMP:
            value = st.items[0][1]
        elif isinstance(st, Assign) and isinstance(st.target, Name) and st.target.name == TEMP and st.op == "=":
            value = st.value
        if value is not None and isinstance(nxt, Jump) and nxt.kind == "return" and isinstance(nxt.value, Name) \
                and nxt.value.name == TEMP:
            body[k:k + 2] = [Jump("return", value)]
        for sub in _sub_blocks(body[k]):
            _untemp(sub)
        k += 1


def _sub_blocks(st: Node) -> list[list[Node]]:
    out = []
    for v in (getattr(st, "then", None), getattr(st, "other", None), getattr(st, "body", None)):
        if isinstance(v, Block):
            out.append(v.body)
    if isinstance(st, gml.Switch):
        out += [b for _, b in st.cases]
    return out


# ====================================================================== entrada del visor
def _owner(rest: str, names) -> str | None:
    """El nombre más largo de `names` tal que `rest` empieza con "nombre_"."""
    best = None
    i = rest.find("_")
    while i > 0:
        if rest[:i] in names:
            best = rest[:i]
        i = rest.find("_", i + 1)
    return best


def describe(name: str, objects, rooms=()) -> dict:
    """`gml_Object_obj_x_Step_0` → objeto obj_x, evento Step_0. También scripts, código de rooms y timelines."""
    out = {"name": name, "kind": "other", "owner": name, "event": ""}
    if name.startswith("gml_Object_"):
        rest = name[len("gml_Object_"):]
        owner = _owner(rest, objects)
        if owner is None:  # sin la lista de objetos: el evento son las dos últimas partes (Step_0)
            parts = rest.rsplit("_", 2)
            owner = parts[0]
        out.update(kind="object", owner=owner, event=rest[len(owner) + 1:])
    elif name.startswith("gml_GlobalScript_"):
        out.update(kind="script", owner=name[len("gml_GlobalScript_"):])
    elif name.startswith("gml_Script_"):
        out.update(kind="script", owner=name[len("gml_Script_"):])
    elif name.startswith(("gml_RoomCC_", "gml_Room_")):
        cc = name.startswith("gml_RoomCC_")
        rest = name[len("gml_RoomCC_" if cc else "gml_Room_"):]
        owner = _owner(rest, rooms) or rest.rsplit("_", 1)[0]
        event = rest[len(owner) + 1:]
        if cc and event.endswith("_Create"):
            event = "instancia " + event[:-len("_Create")]
        out.update(kind="room", owner=owner, event=event)
    elif name.startswith("gml_Timeline_"):
        out.update(kind="timeline", owner=name[len("gml_Timeline_"):])
    return out


class GameCode:
    """El código de un juego compilado: lista de entradas y el código reconstruido de cada una."""

    source = "bytecode"

    def __init__(self, r, chunks: dict, version: int, assets: dict[str, list[str]]):
        self.bc = read(r, chunks, version, assets)
        self.objects = set(assets.get("object", []))
        self.rooms = set(assets.get("room", []))
        self.dc = Decompiler(r, self.bc)
        self._by_name = {e.name: e for e in self.bc.entries}

    def entries(self) -> list[dict]:
        """Las entradas "de primer nivel": las funciones de 2.3 aparecen adentro del script u objeto que las define."""
        return [describe(e.name, self.objects, self.rooms) for e in self.bc.entries if e.parent is None]

    def tree(self, name: str) -> Block | None:
        """El árbol de una entrada; cada sentencia queda con la línea donde aparece en el texto de `get`."""
        e = self._by_name.get(name)
        if e is None:
            return None
        block, _ = self.dc.decompile(e)
        gml.format_numbered(block)
        return block

    def get(self, name: str) -> dict | None:
        e = self._by_name.get(name)
        if e is None:
            return None
        block, warns = self.dc.decompile(e)
        text = gml.format_code(block)
        unresolved = text.count("salta a ") + text.count("¿?")
        return {**describe(name, self.objects, self.rooms), "source": self.source, "text": text,
                "warnings": sorted(set(w.split(" en ")[0] for w in warns)), "unresolved": unresolved}
