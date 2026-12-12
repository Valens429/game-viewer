"""Lectura de scripts compilados `.rpyc` (Ren'Py 6, 7 y 8).

Un .rpyc es el AST de Ren'Py serializado con pickle y comprimido con zlib:
- RPYC2 (Ren'Py ≥ 6.?): cabecera `RENPY RPC2` + tabla de "slots"; el slot 1
  tiene `(datos, sentencias)`.
- RPYC1 (muy viejos): todo el archivo es el pickle comprimido.

El pickle se lee con `safepickle` (sin ejecutar nada) y cada nodo de Ren'Py
se convierte al mismo modelo que produce el parser de `.rpy`.
"""

from __future__ import annotations

import struct
import zlib

from . import model as m
from .lexer import Line
from .parser import Parser
from .pyexpr import literal_string
from .safepickle import full_name, loads_ast, type_name

HEADER = b"RENPY RPC2"


class RpycError(Exception):
    pass


def _slots(data: bytes) -> dict[int, bytes]:
    pos = len(HEADER)
    slots: dict[int, bytes] = {}
    while pos + 12 <= len(data):
        slot, start, length = struct.unpack("<III", data[pos:pos + 12])
        pos += 12
        if slot == 0:
            break
        slots[slot] = data[start:start + length]
    return slots


def load_statements(data: bytes) -> list:
    """Devuelve la lista de nodos de Ren'Py (objetos falsos) de un .rpyc."""
    candidates: list[bytes] = []
    if data.startswith(HEADER):
        slots = _slots(data)
        candidates = [slots[k] for k in sorted(slots)]
        if not candidates:
            raise RpycError("El archivo .rpyc no tiene datos")
    else:
        candidates = [data]
    last: Exception | None = None
    for raw in candidates:
        try:
            obj = loads_ast(zlib.decompress(raw))
        except Exception as exc:  # zlib o pickle inválido
            last = exc
            continue
        if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[1], list):
            return obj[1]
        if isinstance(obj, list):
            return obj
        last = RpycError("contenido inesperado")
    if data.startswith(HEADER):
        raise RpycError(f"No se pudo leer el contenido ({last})")
    raise RpycError("No es un .rpyc reconocible (cabecera desconocida; puede estar modificado por el juego)")


# --------------------------------------------------------------- conversión

def _s(x) -> str:
    if x is None:
        return ""
    if isinstance(x, bytes):
        return x.decode("utf-8", "replace")
    return str(x)


def _get(n, attr, default=None):
    try:
        return getattr(n, attr)
    except AttributeError:
        return default


def pycode_source(pc) -> str:
    if pc is None:
        return ""
    if isinstance(pc, str):
        return str(pc)
    src = _get(pc, "source")
    if src is None:
        st = _get(pc, "_state")
        if isinstance(st, tuple) and len(st) > 1:
            src = st[1]
    return _s(src)


def _params(p) -> str | None:
    if p is None:
        return None
    names = []
    for item in _get(p, "parameters", None) or []:
        if isinstance(item, (tuple, list)) and item:
            names.append(_s(item[0]) if len(item) < 2 or item[1] is None else f"{_s(item[0])}={_s(item[1])}")
        elif hasattr(item, "name"):
            names.append(_s(item.name))
    return f"({', '.join(names)})"


def _args(a) -> str | None:
    if a is None:
        return None
    parts = []
    for item in _get(a, "arguments", None) or []:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            parts.append(_s(item[1]) if item[0] is None else f"{_s(item[0])}={_s(item[1])}")
    return f"({', '.join(parts)})"


def _imspec_extra(spec) -> tuple[str | None, str | None]:
    """(capa, tag) de un imspec: (name, expression, tag, at_list, layer, zorder, behind) o (name, at_list, layer)."""
    if not spec:
        return None, None
    spec = tuple(spec)
    if len(spec) >= 6:
        return (_s(spec[4]) or None) if spec[4] else None, (_s(spec[2]) or None) if spec[2] else None
    if len(spec) >= 3 and spec[2]:
        return _s(spec[2]) or None, None
    return None, None


def _imspec(spec) -> tuple[str, str | None]:
    if not spec:
        return "", None
    spec = tuple(spec)
    name = spec[0]
    expression = spec[1] if len(spec) >= 6 else None
    at_list = spec[3] if len(spec) >= 6 else (spec[1] if len(spec) >= 2 else None)
    if expression:
        image = _s(expression)
    elif isinstance(name, (tuple, list)):
        image = " ".join(_s(x) for x in name)
    else:
        image = _s(name)
    at = ", ".join(_s(x) for x in at_list) if isinstance(at_list, (list, tuple)) and at_list else None
    return image, at


def _collect_strings(obj, out: list[str], seen: set[int], budget: list[int]) -> None:
    if budget[0] <= 0:
        return
    budget[0] -= 1
    if isinstance(obj, str):
        out.append(str(obj))
        return
    if isinstance(obj, (int, float, bool, bytes)) or obj is None:
        return
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, dict):
        for k, v in obj.items():
            _collect_strings(k, out, seen, budget)
            _collect_strings(v, out, seen, budget)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for v in obj:
            _collect_strings(v, out, seen, budget)
    d = getattr(obj, "__dict__", None)
    if isinstance(d, dict):
        for v in d.values():
            _collect_strings(v, out, seen, budget)


class Converter:
    def __init__(self, file: str):
        self.file = file
        self.parser = Parser(file)
        self.warnings: list[dict] = []
        self.unknown: dict[str, int] = {}
        self.max_line = 0

    def block(self, nodes) -> list[m.Stmt]:
        out: list[m.Stmt] = []
        for n in nodes or []:
            out += self.node(n)
        # `menu nombre:` compila a: Label(nombre, bloque vacío), Say(interact=False), Menu.
        # Se vuelve a juntar en un solo Menu con nombre y texto.
        merged: list[m.Stmt] = []
        for st in out:
            if isinstance(st, m.Menu):
                if merged and isinstance(merged[-1], m.Say) and getattr(merged[-1], "_caption", False) \
                        and not st.captions:
                    st.captions.append(merged.pop())
                if merged and isinstance(merged[-1], m.Label) and not merged[-1].block and st.name is None:
                    st.name = merged.pop().name
            merged.append(st)
        return merged

    def node(self, n) -> list[m.Stmt]:
        k = type_name(n)
        f = self.file
        line = _get(n, "linenumber", 0) or 0
        if isinstance(line, int):
            self.max_line = max(self.max_line, line)
        g = lambda a, d=None: _get(n, a, d)  # noqa: E731

        if k == "Label":
            return [m.Label(f, line, _s(g("name")), _params(g("parameters")), self.block(g("block")))]
        if k in ("Say", "TranslateSay"):
            if k == "TranslateSay" and g("language") is not None:
                return []
            return [self._say(n, line)]
        if k == "Menu":
            return [self._menu(n, line)]
        if k == "Jump":
            return [m.Jump(f, line, _s(g("target")), bool(g("expression")))]
        if k == "Call":
            return [m.Call(f, line, _s(g("label")), bool(g("expression")), _args(g("arguments")))]
        if k == "Return":
            e = g("expression")
            return [m.Return(f, line, _s(e) if e else None)]
        if k == "If":
            entries = list(g("entries") or [])
            out = []
            for i, ent in enumerate(entries):
                cond, blk = (ent[0], ent[1]) if isinstance(ent, (tuple, list)) and len(ent) >= 2 else (None, [])
                cs = _s(cond).strip()
                is_else = cs == "True" and i == len(entries) - 1 and i > 0
                out.append(m.IfEntry(line, None if is_else else cs, self.block(blk)))
            return [m.If(f, line, out)]
        if k == "While":
            return [m.While(f, line, _s(g("condition")), self.block(g("block")))]
        if k in ("Python", "EarlyPython"):
            code = pycode_source(g("code"))
            return [m.Python(f, line, code, "block" if "\n" in code else "line", init=(k == "EarlyPython"))]
        if k == "Init":
            prio = g("priority", 0)
            block = self.block(g("block"))
            for st in block:
                if isinstance(st, m.Python):
                    st.init = True
            return [m.Init(f, line, prio if isinstance(prio, int) else 0, block)]
        if k in ("Define", "Default"):
            name = _s(g("varname"))
            store = _s(g("store", "store"))
            if store.startswith("store."):
                name = f"{store[6:]}.{name}"
            expr = pycode_source(g("code"))
            if k == "Default":
                return [m.Default(f, line, name, expr)]
            return [m.Define(f, line, name, expr, _s(g("operator", "=")) or "=")]
        if k in ("Show", "Scene", "Hide"):
            image, at = _imspec(g("imspec"))
            action = k.lower()
            if action == "scene" and not image:
                return [m.ShowImage(f, line, "scene", "", None, None)]
            layer, tag = _imspec_extra(g("imspec"))
            spec = tuple(g("imspec") or ())
            z = (_s(spec[5]) or None) if len(spec) >= 6 and spec[5] else None
            return [m.ShowImage(f, line, action, image, at, None, layer, tag, z)]
        if k == "With":
            if g("paired") is not None:
                return []
            expr = _s(g("expr"))
            return [] if expr in ("", "None") else [m.With(f, line, expr)]
        if k == "Image":
            name = g("imgname")
            name = " ".join(_s(x) for x in name) if isinstance(name, (tuple, list)) else _s(name)
            code = g("code")
            return [m.ImageDef(f, line, name, pycode_source(code) if code is not None else None)]
        if k == "Screen":
            sc = g("screen")
            name = _s(_get(sc, "name", "?"))
            strings: list[str] = []
            _collect_strings(sc, strings, set(), [20000])
            return [m.Screen(f, line, name, "\n".join(strings))]
        if k == "Translate":
            return self.block(g("block")) if g("language") is None else []
        if k in ("EndTranslate", "TranslateString", "TranslateBlock", "TranslateEarlyBlock",
                 "TranslatePython", "Pass", "PostUserStatement"):
            return []
        if k == "UserStatement":
            text = _s(g("line")).strip()
            if not text:
                return []
            st, _ = self.parser.statement([Line(f, line, 0, text)], 0)
            return [st] if st is not None else []
        if k in ("Transform", "Style", "Testcase", "RPY", "ShowLayer", "Camera"):
            return [m.Other(f, line, k.lower(), k)]
        self.unknown[full_name(n)] = self.unknown.get(full_name(n), 0) + 1
        return [m.Other(f, line, k, f"<{full_name(n)}>")]

    def _say(self, n, line: int) -> m.Say:
        who = _get(n, "who")
        what = _s(_get(n, "what"))
        attrs = [_s(a) for a in (_get(n, "attributes") or [])]
        literal = False
        who_s = None
        if who is not None:
            who_s = _s(who).strip()
            lit = literal_string(who_s) if who_s[:1] in "\"'`" else None
            if lit is not None:
                who_s, literal = lit, True
        st = m.Say(self.file, line, who_s, what, literal, attrs)
        if _get(n, "interact", True) is False:
            st._caption = True  # type: ignore[attr-defined]
        return st

    def _menu(self, n, line: int) -> m.Menu:
        menu = m.Menu(self.file, line)
        set_var = _get(n, "set")
        menu.set_var = _s(set_var) if set_var else None
        for item in _get(n, "items") or []:
            if not isinstance(item, (tuple, list)) or len(item) < 3:
                continue
            text, cond, blk = item[0], item[1], item[2]
            if blk is None:
                menu.captions.append(m.Say(self.file, line, None, _s(text)))
                continue
            cs = _s(cond).strip() if cond is not None else ""
            menu.choices.append(m.MenuChoice(line, _s(text), None if cs in ("", "True") else cs, None,
                                             self.block(blk)))
        return menu


def count_translations(data: bytes) -> tuple[int, int]:
    """(bloques de diálogo, strings) traducidos en un .rpyc de tl/."""
    dialogue = strings = 0
    stack = list(load_statements(data))
    while stack:
        n = stack.pop()
        k = type_name(n)
        if k in ("Translate", "TranslateSay") and _get(n, "language") is not None:
            dialogue += 1
        elif k == "TranslateString":
            strings += 1
        elif k in ("Init", "Label", "TranslateBlock", "TranslateEarlyBlock"):
            stack.extend(_get(n, "block") or [])
    return dialogue, strings


def read_rpyc(data: bytes, filename: str) -> tuple[list[m.Stmt], list[dict]]:
    """Lee un .rpyc y lo convierte al modelo. Lanza RpycError si no se puede."""
    nodes = load_statements(data)
    conv = Converter(filename)
    stmts = conv.block(nodes)
    warnings = conv.warnings
    for name, count in conv.unknown.items():
        warnings.append({"level": "info", "file": filename, "line": None,
                         "message": f"Sentencia desconocida en el .rpyc: {name} ({count} veces)"})
    return stmts, warnings
