"""Textos de un juego Ren'Py: diálogo, opciones, nombres, cadenas con `_()` y textos de pantallas."""

from __future__ import annotations

import ast
import re

from .. import model as m
from ..lexer import scan_string
from ..loader import GameSource, classify
from ..parser import parse_source
from ..rpyc import RpycError, read_rpyc
from ..textutil import decode_string
from .units import Catalog

# `text "..."`, `textbutton "..."`, `label "..."` (Ren'Py los traduce solo) y `_("...")` en cualquier parte
_SCREEN_TEXT = re.compile(r"^\s*(?:textbutton|text|label)\s+(?=[\"'])|\b__?\(\s*(?=[\"'])", re.M)
_TRANSLATE_FUNCS = {"_", "__", "renpy.translate_string"}


def extract_renpy(src: GameSource, files: list[str], cat: Catalog) -> None:
    scripts = [f for f in files if not f.startswith("tl/")]
    rpy = {f for f in scripts if classify(f) == "rpy"}
    compiled = [f for f in scripts if classify(f) == "rpyc" and f[:-1] not in rpy]
    for f in sorted(rpy | set(compiled)):
        try:
            if f in rpy:
                stmts, _ = parse_source(src.read_text(f)[0], f)
            else:
                stmts, _ = read_rpyc(src.read_bytes(f), f)
        except (OSError, KeyError, RpycError) as exc:
            cat.warnings.append(f"No se pudo leer {f}: {exc}")
            continue
        _walk(stmts, f, f in rpy, cat)
    if compiled:
        cat.warnings.append("En los scripts compilados (.rpyc) no se extraen los textos de las pantallas.")


def _walk(stmts: list, f: str, is_source: bool, cat: Catalog) -> None:
    for st in stmts:
        if isinstance(st, m.Say):
            _say(st, f, cat)
        elif isinstance(st, m.Menu):
            for say in st.captions:
                _say(say, f, cat)
            for ch in st.choices:
                cat.add(ch.text, "opcion", f)
                _walk(ch.block, f, is_source, cat)
        elif isinstance(st, m.If):
            for entry in st.entries:
                _walk(entry.block, f, is_source, cat)
        elif isinstance(st, (m.Label, m.While, m.Init)):
            _walk(st.block, f, is_source, cat)
        elif isinstance(st, (m.Define, m.Default)):
            _python(st.expr, f, cat)
        elif isinstance(st, m.Python):
            _python(st.code, f, cat)
        elif isinstance(st, m.Screen) and is_source:
            _screen(st.source, f, cat)


def _say(st: m.Say, f: str, cat: Catalog) -> None:
    if st.who_literal:
        cat.add(st.who, "nombre", f)
    cat.add(st.text, "dialogo", f, st.who)


def _python(code: str, f: str, cat: Catalog) -> None:
    try:
        tree = ast.parse(code.strip())  # solo se lee el árbol, no se ejecuta
    except (SyntaxError, ValueError, RecursionError):
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = _dotted(node.func)
        first = node.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            continue
        if name == "Character":
            cat.add(first.value, "nombre", f)
        elif name in _TRANSLATE_FUNCS:
            # `Character(_("Mara"))`: el nombre entra por acá
            cat.add(first.value, "interfaz", f)


def _dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _screen(source: str, f: str, cat: Catalog) -> None:
    for match in _SCREEN_TEXT.finditer(source):
        start = match.end()
        end, _, closed = scan_string(source, start, len(source))
        if closed:
            cat.add(decode_string(source[start:end]), "interfaz", f)
