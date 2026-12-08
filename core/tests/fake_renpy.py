"""Construye juegos "compilados" falsos para los tests.

Imita las clases de `renpy.ast` (mismos nombres de módulo y atributos que usa
Ren'Py) para generar `.rpyc` y `.rpa` sin tener Ren'Py instalado. El juego
compilado se arma a partir del modelo que produce nuestro parser de `.rpy`,
así se puede comparar el análisis de ambas versiones del mismo juego.
"""

from __future__ import annotations

import pickle
import struct
import sys
import types
import zlib

from rpyview import model as m


def _module(name: str) -> types.ModuleType:
    mod = sys.modules.get(name)
    if mod is None:
        mod = types.ModuleType(name)
        sys.modules[name] = mod
    return mod


renpy = _module("renpy")
A = _module("renpy.ast")
renpy.ast = A
_module("renpy.sl2")
SL = _module("renpy.sl2.slast")


def _node_class(mod, name, slots=None):
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    ns = {"__module__": mod.__name__, "__qualname__": name, "__init__": __init__}
    if slots:
        ns["__slots__"] = slots
    cls = type(name, (object,), ns)
    setattr(mod, name, cls)
    return cls


class PyExpr(str):
    def __new__(cls, s, filename="game/x.rpy", linenumber=1):
        obj = str.__new__(cls, s)
        obj.filename = filename
        obj.linenumber = linenumber
        return obj

    def __getnewargs__(self):
        return (str(self), self.filename, self.linenumber)


PyExpr.__module__ = "renpy.ast"
A.PyExpr = PyExpr


class PyCode:
    def __init__(self, source, mode="exec"):
        self.source = PyExpr(source)
        self.location = ("game/x.rpy", 1)
        self.mode = mode

    def __getstate__(self):
        return (1, self.source, self.location, self.mode)

    def __setstate__(self, state):
        _, self.source, self.location, self.mode = state


PyCode.__module__ = "renpy.ast"
A.PyCode = PyCode

# Say usa __slots__ como en Ren'Py 8 (estado (None, {slots})).
Say = _node_class(A, "Say", slots=("filename", "linenumber", "who", "what", "attributes", "interact",
                                   "with_", "next", "name", "identifier"))
for _n in ("Label", "Menu", "Jump", "Call", "Return", "If", "While", "Python", "Init", "Define", "Default",
           "Show", "Scene", "Hide", "With", "Image", "Screen", "Translate", "EndTranslate", "UserStatement",
           "Pass", "ArgumentInfo"):
    globals()[_n] = _node_class(A, _n)
SLScreen = _node_class(SL, "SLScreen")
SLDisplayable = _node_class(SL, "SLDisplayable")


class Builder:
    def __init__(self, filename: str):
        self.f = filename

    def loc(self, st) -> dict:
        return {"filename": self.f, "linenumber": st.line}

    def block(self, stmts) -> list:
        out = []
        for st in stmts:
            out += self.stmt(st)
        return out

    def say(self, st: m.Say, interact=True):
        who = None
        if st.who is not None:
            who = '"%s"' % st.who if st.who_literal else st.who
        node = Say(**self.loc(st), who=who, what=st.text, attributes=tuple(st.attributes) or None,
                   interact=interact, with_=None, next=None, name=None, identifier="id")
        return node

    def stmt(self, st) -> list:
        L = self.loc(st)
        if isinstance(st, m.Label):
            return [Label(**L, name=st.name, block=self.block(st.block), parameters=None, hide=False)]
        if isinstance(st, m.Say):
            return [Translate(**L, identifier="id", language=None, block=[self.say(st)]), EndTranslate(**L)]
        if isinstance(st, m.Menu):
            out = []
            if st.name:
                out.append(Label(**L, name=st.name, block=[], parameters=None, hide=False))
            items = []
            for c in st.captions:
                if c.who is None:
                    items.append((c.text, PyExpr("True"), None))
                else:
                    out.append(self.say(c, interact=False))
            for ch in st.choices:
                items.append((ch.text, PyExpr(ch.condition or "True"), self.block(ch.block)))
            out.append(Menu(**L, items=items, set=st.set_var, with_=None, has_caption=bool(st.captions)))
            return out
        if isinstance(st, m.Jump):
            return [Jump(**L, target=st.target, expression=st.expression)]
        if isinstance(st, m.Call):
            return [Call(**L, label=st.target, expression=st.expression, arguments=None)]
        if isinstance(st, m.CallScreen):
            verb = "show" if st.show_only else "call"
            return [UserStatement(**L, line=f"{verb} screen {st.screen}", block=[])]
        if isinstance(st, m.Return):
            return [Return(**L, expression=st.expr)]
        if isinstance(st, m.If):
            return [If(**L, entries=[(PyExpr(e.condition or "True"), self.block(e.block)) for e in st.entries])]
        if isinstance(st, m.While):
            return [While(**L, condition=PyExpr(st.condition), block=self.block(st.block))]
        if isinstance(st, m.Python):
            node = Python(**L, code=PyCode(st.code), hide=False, store="store")
            return [Init(**L, priority=0, block=[node])] if st.init else [node]
        if isinstance(st, (m.Define, m.Default)):
            store, _, var = st.name.rpartition(".")
            cls = Define if isinstance(st, m.Define) else Default
            node = cls(**L, varname=var, code=PyCode(st.expr, "eval"), store="store." + store if store else "store",
                       operator="=")
            return [Init(**L, priority=0, block=[node])]
        if isinstance(st, m.ShowImage):
            spec = (tuple(st.image.split()), None, None, [st.at] if st.at else [], "master", None, [])
            cls = {"scene": Scene, "show": Show, "hide": Hide}[st.action]
            nodes = [cls(**L, imspec=spec if st.image else None, layer="master", atl=None)]
            if st.with_:
                nodes = [With(**L, expr="None", paired=st.with_), *nodes, With(**L, expr=st.with_, paired=None)]
            return nodes
        if isinstance(st, m.With):
            return [With(**L, expr=st.expr, paired=None)]
        if isinstance(st, m.Audio):
            text = f"{st.action} {st.channel}" + (f" {st.sound}" if st.sound else "")
            if st.action == "voice":
                text = f"voice {st.sound}"
            return [UserStatement(**L, line=text, block=[])]
        if isinstance(st, m.ImageDef):
            node = Image(**L, imgname=tuple(st.name.split()), code=PyCode(st.expr, "eval") if st.expr else None,
                         atl=None)
            return [Init(**L, priority=500, block=[node])]
        if isinstance(st, m.Init):
            return [Init(**L, priority=st.priority, block=self.block(st.block))]
        if isinstance(st, m.Screen):
            kids = [SLDisplayable(keyword=[("raw", ln)], children=[]) for ln in st.source.splitlines()]
            screen = SLScreen(name=st.name, children=kids, keyword=[])
            return [Init(**L, priority=-500, block=[Screen(**L, screen=screen)])]
        return [Pass(**L)]


def build_rpyc(stmts: list[m.Stmt], filename: str, protocol: int = 2) -> bytes:
    nodes = Builder(filename).block(stmts)
    payload = zlib.compress(pickle.dumps(({"version": 5003000, "key": "x"}, nodes), protocol))
    header = b"RENPY RPC2"
    start = len(header) + 24
    return header + struct.pack("<III", 1, start, len(payload)) + struct.pack("<III", 0, 0, 0) + payload


def build_rpa(files: dict[str, bytes], key: int = 0x42424242) -> bytes:
    header_len = len(b"RPA-3.0 %016x %08x\n" % (0, 0))
    data = bytearray()
    index = {}
    for name, content in files.items():
        offset = header_len + len(data)
        index[name] = [(offset ^ key, len(content) ^ key, b"")]
        data += content
    idx = zlib.compress(pickle.dumps(index, 2))
    header = b"RPA-3.0 %016x %08x\n" % (header_len + len(data), key)
    return header + bytes(data) + idx
