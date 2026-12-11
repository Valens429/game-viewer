"""Análisis estático de código Python embebido (nunca se ejecuta)."""

from __future__ import annotations

import ast
import re

CHARACTER_FUNCS = {"Character", "DynamicCharacter", "NVLCharacter", "ADVCharacter", "SpeakerCharacter"}
IGNORED_PREFIXES = (
    "config.", "gui.", "build.", "style.", "preferences.", "renpy.", "audio.", "_", "store._",
    "define.", "layout.", "theme.", "achievement.", "iap.", "updater.", "im.", "ui.",
)
IGNORED_NAMES = {
    "renpy", "config", "gui", "build", "style", "store", "persistent", "True", "False", "None",
    "len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "min", "max", "abs",
    "range", "sum", "any", "all", "sorted", "round", "isinstance", "hasattr", "getattr", "_",
    "ui", "im", "preferences", "achievement",
}

_JUMP_RES = [
    re.compile(r"renpy\.jump\s*\(\s*(['\"])([\w.]+)\1"),
    re.compile(r"\bJump\s*\(\s*(['\"])([\w.]+)\1"),
    re.compile(r"\bStart\s*\(\s*(['\"])([\w.]+)\1"),
]
_CALL_RES = [
    re.compile(r"renpy\.call\s*\(\s*(['\"])([\w.]+)\1"),
    re.compile(r"renpy\.call_in_new_context\s*\(\s*(['\"])([\w.]+)\1"),
    re.compile(r"\bCall\s*\(\s*(['\"])([\w.]+)\1"),
]
_END_RE = re.compile(r"\bgame_end\s*\(|\bgame_restart\s*\(|renpy\.full_restart\s*\(|renpy\.quit\s*\(|\bMainMenu\s*\(\s*confirm\s*=\s*False|renpy\.end_replay\s*\(")
_CALL_SCREEN_RE = re.compile(r"renpy\.(?:call_screen|show_screen)\s*\(\s*(['\"])(\w+)\1")


# GameMaker: `global.x` no es Python válido (`global` es palabra reservada). Se lee como `globaL.x` (mismo largo, así
# las posiciones del texto no cambian) y `dotted` lo devuelve como `global.x`.
_GLOBAL_RE = re.compile(r"\bglobal(?=\s*\.)")
GLOBAL_ALIAS = "globaL"


def py_source(code: str) -> str:
    """El texto listo para `ast.parse` (cambia `global.` por un nombre válido del mismo largo)."""
    return _GLOBAL_RE.sub(GLOBAL_ALIAS, code) if "global" in code else code


def _parse(code: str, mode: str = "exec") -> ast.AST | None:
    code = py_source(code)
    try:
        return ast.parse(code.strip() if mode == "eval" else code, mode=mode)
    except (SyntaxError, ValueError):
        if mode == "exec":
            try:
                import textwrap
                return ast.parse(textwrap.dedent(code), mode=mode)
            except (SyntaxError, ValueError):
                return None
        return None


def dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append("global" if node.id == GLOBAL_ALIAS and parts else node.id)
        name = ".".join(reversed(parts))
        return name[6:] if name.startswith("store.") else name
    return None


def is_tracked(name: str) -> bool:
    if not name or name in IGNORED_NAMES:
        return False
    return not name.startswith(IGNORED_PREFIXES)


def _target_names(t: ast.AST) -> list[str]:
    if isinstance(t, (ast.Tuple, ast.List)):
        out = []
        for e in t.elts:
            out += _target_names(e)
        return out
    if isinstance(t, ast.Subscript):
        name = dotted(t.value)
        return [name] if name else []
    if isinstance(t, ast.Starred):
        return _target_names(t.value)
    name = dotted(t)
    return [name] if name else []


_OPS = {
    ast.Add: "+=", ast.Sub: "-=", ast.Mult: "*=", ast.Div: "/=", ast.FloorDiv: "//=",
    ast.Mod: "%=", ast.BitOr: "|=", ast.BitAnd: "&=", ast.Pow: "**=",
}


class _AssignVisitor(ast.NodeVisitor):
    def __init__(self, code: str):
        self.code = code
        self.out: list[tuple[str, str, str]] = []

    def _seg(self, node: ast.AST) -> str:
        return (ast.get_source_segment(self.code, node) or "").strip()

    # no entrar en funciones ni clases: no son estado del juego
    def visit_FunctionDef(self, node):  # noqa: N802
        pass

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef

    def visit_Assign(self, node):  # noqa: N802
        for t in node.targets:
            for name in _target_names(t):
                self.out.append((name, "=", self._seg(node)))
        self.generic_visit(node)

    def visit_AugAssign(self, node):  # noqa: N802
        for name in _target_names(node.target):
            self.out.append((name, _OPS.get(type(node.op), "op="), self._seg(node)))
        self.generic_visit(node)

    def visit_AnnAssign(self, node):  # noqa: N802
        if node.value is not None:
            for name in _target_names(node.target):
                self.out.append((name, "=", self._seg(node)))


def assignments(code: str) -> list[tuple[str, str, str]]:
    """Asignaciones a variables: (nombre, operador, texto de la sentencia)."""
    tree = _parse(code)
    if tree is None:
        return []
    v = _AssignVisitor(code)
    v.visit(tree)
    return [a for a in v.out if is_tracked(a[0]) or a[0].startswith("persistent.")]


class _ReadVisitor(ast.NodeVisitor):
    def __init__(self):
        self.names: list[str] = []

    def visit_Attribute(self, node):  # noqa: N802
        name = dotted(node)
        if name and (name.startswith("persistent.") or "." in name and is_tracked(name)):
            self.names.append(name)
            return
        self.generic_visit(node)

    def visit_Name(self, node):  # noqa: N802
        if isinstance(node.ctx, ast.Load):
            self.names.append(node.id)

    def visit_Lambda(self, node):  # noqa: N802
        pass


def reads(expr: str) -> list[str]:
    tree = _parse(expr, "eval") or _parse(expr)
    if tree is None:
        return []
    v = _ReadVisitor()
    v.visit(tree)
    seen = []
    for n in v.names:
        if n not in seen:
            seen.append(n)
    return seen


def literal_string(expr: str) -> str | None:
    try:
        val = ast.literal_eval(expr.strip())
    except (ValueError, SyntaxError):
        return None
    return val if isinstance(val, str) else None


def character_info(expr: str) -> dict | None:
    """Si `expr` es Character(...), devuelve nombre, color, imagen y tipo."""
    tree = _parse(expr, "eval")
    if not isinstance(tree, ast.Expression) or not isinstance(tree.body, ast.Call):
        return None
    call = tree.body
    fname = dotted(call.func) or ""
    if fname.split(".")[-1] not in CHARACTER_FUNCS:
        return None
    info: dict = {"name": None, "color": None, "image": None, "kind": "adv", "dynamic": False}
    if call.args:
        info["name"] = _str_value(call.args[0], expr)
        if fname.endswith("DynamicCharacter") and info["name"]:
            info["name"] = f"[{info['name']}]"
            info["dynamic"] = True
    for kw in call.keywords:
        if kw.arg in ("color", "who_color") and info["color"] is None:
            info["color"] = _str_value(kw.value, expr)
        elif kw.arg == "image":
            info["image"] = _str_value(kw.value, expr)
        elif kw.arg == "kind":
            k = dotted(kw.value) or ""
            if k == "nvl" or k.endswith("nvl"):
                info["kind"] = "nvl"
        elif kw.arg == "name" and info["name"] is None:
            info["name"] = _str_value(kw.value, expr)
        elif kw.arg == "dynamic" and isinstance(kw.value, ast.Constant) and kw.value.value:
            info["dynamic"] = True
    if fname.endswith("NVLCharacter"):
        info["kind"] = "nvl"
    return info


def _str_value(node: ast.AST, src: str) -> str | None:
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Call) and dotted(node.func) in ("_", "__", "renpy.translate_string") and node.args:
        return _str_value(node.args[0], src)
    seg = ast.get_source_segment(src, node)
    return seg


def character_assignments(code: str) -> list[tuple[str, str]]:
    """`x = Character(...)` dentro de bloques python: (variable, expresión)."""
    tree = _parse(code)
    if tree is None:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fname = dotted(node.value.func) or ""
            if fname.split(".")[-1] in CHARACTER_FUNCS:
                seg = ast.get_source_segment(code, node.value) or ""
                for t in node.targets:
                    name = dotted(t)
                    if name:
                        out.append((name, seg))
    return out


def label_refs(code: str) -> dict[str, list[str]]:
    """Referencias a labels en código o pantallas: Jump("x"), renpy.call("y")..."""
    jumps, calls = [], []
    for rx in _JUMP_RES:
        jumps += [m.group(2) for m in rx.finditer(code)]
    for rx in _CALL_RES:
        calls += [m.group(2) for m in rx.finditer(code)]
    return {"jump": jumps, "call": calls}


_LOOSE_JUMP = re.compile(r"\b\w*(?:jump|label|goto|target)\w*\s*=\s*(['\"])([\w.]+)\1", re.I)


def loose_label_refs(code: str) -> list[str]:
    """Argumentos como `Function(locked_jump, jump_label="x")`: acciones propias del juego que saltan a una label."""
    return [m.group(2) for m in _LOOSE_JUMP.finditer(code)]


def ends_game(code: str) -> bool:
    return bool(_END_RE.search(code))


def screen_refs(code: str) -> list[str]:
    return [m.group(2) for m in _CALL_SCREEN_RE.finditer(code)]
