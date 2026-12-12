"""Cómo arma el juego a sus personajes: `image x = LiveComposite(...)`, ConditionSwitch y layeredimage.

Nunca se ejecuta nada: las expresiones se leen con `ast` y se convierten en un árbol simple que el
visor puede dibujar en el navegador:

  {"k": "file", "path": "images/a.webp"}                 una imagen suelta
  {"k": "ref", "name": "angeleyes"}                      otra imagen declarada (otro `image`)
  {"k": "null"}                                          nada (Null())
  {"k": "switch", "cases": [{"cond": "x == 1", "n": …}]} ConditionSwitch: la primera condición cierta
  {"k": "comp", "size": [w, h] | None,
   "layers": [{"pos": [x, y], "n": …}]}                  Composite / LiveComposite
  {"k": "layered", "groups": …}                          layeredimage
  {"k": "unknown", "text": "…"}                          algo que no se entiende
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict

_COMPOSITE = {"LiveComposite", "Composite", "im.Composite"}
_WRAPPERS = {"Flatten", "im.Recolor", "im.MatrixColor", "im.Alpha", "im.Rotozoom", "im.Grayscale", "im.Sepia",
             "im.Twocolor", "im.Crop", "im.Tile", "im.AlphaMask", "AlphaMask", "Animation", "Blur"}
_COND_EQ = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*==\s*(?:'([^']*)'|\"([^\"]*)\"|(True|False|None|-?\d+))\s*$")


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _name(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _num(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        v = _num(node.operand)
        return -v if v is not None else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
        return _num(node.operand)
    # aritmética simple de constantes: `(500+20, 980-88)`, `1920/2`, `300*2`
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv)):
        a, b = _num(node.left), _num(node.right)
        if a is None or b is None:
            return None
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if b == 0:
            return None
        return a / b if isinstance(node.op, ast.Div) else a // b
    return None


def _pair(node: ast.AST) -> list[float] | None:
    if isinstance(node, (ast.Tuple, ast.List)) and len(node.elts) == 2:
        a, b = _num(node.elts[0]), _num(node.elts[1])
        if a is not None and b is not None:
            return [a, b]
    return None


def _string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call) and _name(node.func) in ("_", "__") and node.args:  # textos traducibles
        node = node.args[0]
    # `"gui/textbox%s.webp" % screen_size`: se toma la variante de PC (sin sufijo)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) \
            and isinstance(node.left.value, str) and node.left.value.count("%s") == 1:
        return node.left.value.replace("%s", "")
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _is_file(s: str) -> bool:
    return bool(re.search(r"\.(png|jpe?g|webp|gif|avif|bmp|svg)$", s, re.I))


def _disp(node: ast.AST, src: str) -> dict:
    s = _string(node)
    if s is not None:
        if _HEX.match(s.strip()):  # `image bg = "#0000cc"`: Ren'Py lo toma como color liso
            return {"k": "color", "color": s.strip()}
        if _is_file(s):
            return {"k": "file", "path": s}
        return {"k": "ref", "name": " ".join(s.split())}
    if isinstance(node, ast.Call):
        fn = _name(node.func) or ""
        args = node.args
        if fn == "Null":
            return {"k": "null"}
        if fn in ("Image", "im.Image"):
            p = _string(args[0]) if args else None
            if p:
                return {"k": "file", "path": p}
        if fn == "ImageReference":
            p = _string(args[0]) if args else None
            if p:
                return {"k": "ref", "name": " ".join(p.split())}
        if fn == "ConditionSwitch":
            cases = []
            for i in range(0, len(args) - 1, 2):
                cond = _string(args[i])
                if cond is None:  # `True` sin comillas u otra expresión: vale su texto
                    cond = ast.get_source_segment(src, args[i])
                if cond is None:
                    return {"k": "unknown", "text": ast.get_source_segment(src, node) or fn}
                cases.append({"cond": cond, "n": _disp(args[i + 1], src)})
            return {"k": "switch", "cases": cases}
        if fn in _COMPOSITE:
            size = _pair(args[0]) if args else None
            layers = []
            rest = args[1:] if size is not None else args
            for i in range(0, len(rest) - 1, 2):
                pos = _pair(rest[i])
                if pos is None:
                    return {"k": "unknown", "text": ast.get_source_segment(src, node) or fn}
                layers.append({"pos": pos, "n": _disp(rest[i + 1], src)})
            return {"k": "comp", "size": size, "layers": layers}
        if fn in ("im.Scale", "im.AlphaMask") and fn == "im.Scale" and len(args) >= 3:
            w, h = _num(args[1]), _num(args[2])
            if w is not None and h is not None:
                return {"k": "xform", "n": _disp(args[0], src), "size": [w, h]}
        if fn == "im.FactorScale" and len(args) >= 2:
            z = _num(args[1])
            zy = _num(args[2]) if len(args) > 2 else z
            if z is not None:
                return {"k": "xform", "n": _disp(args[0], src), "xzoom": z, "yzoom": zy if zy is not None else z}
        if fn == "im.Flip" and args:
            horiz = any(k.arg == "horizontal" and isinstance(k.value, ast.Constant) and k.value.value for k in node.keywords)
            inner = _disp(args[0], src)
            return {"k": "xform", "n": inner, "xzoom": -1.0, "yzoom": 1.0} if horiz else inner
        if fn in ("Transform", "At") and args:
            inner = _disp(args[0], src)
            props: dict = {}
            for kw in node.keywords:
                v = _num(kw.value)
                if kw.arg in ("zoom", "xzoom", "yzoom") and v is not None:
                    props[kw.arg] = v
                elif kw.arg in ("size", "xysize") and _pair(kw.value):
                    props["size"] = _pair(kw.value)
                elif kw.arg == "matrixcolor" and isinstance(kw.value, ast.Call)                         and _name(kw.value.func) == "ColorizeMatrix" and len(kw.value.args) == 2:
                    a, b = (_string(x) for x in kw.value.args)
                    if a and a == b:  # todo pintado de un color (p. ej. pantalla negra)
                        props["solid"] = a
            return {"k": "xform", "n": inner, **props} if props else inner
        if fn in _WRAPPERS and args:
            return _disp(args[0], src)
        if fn == "Crop" and len(args) >= 2:  # Crop(rect, child)
            return _disp(args[1], src)
        if fn in ("Solid", "Color"):
            c = _string(args[0]) if args else None
            if c is None:
                for kw in node.keywords:
                    if kw.arg == "color":
                        c = _string(kw.value)
            if c:
                out = {"k": "color", "color": c}
                for kw in node.keywords:
                    if kw.arg in ("xysize", "size") and _pair(kw.value):
                        out["size"] = _pair(kw.value)
                return out
        if fn in ("Text", "ParameterizedText"):
            t = _string(args[0]) if args else None
            return {"k": "text", "text": t}
        if fn in ("Fixed", "Window") and args:
            return {"k": "comp", "size": None, "layers": [{"pos": [0, 0], "n": _disp(a, src)} for a in args]}
        if fn in ("Movie",):
            return {"k": "null"}
        if fn == "WhileSpeaking" and len(args) >= 3:
            # boca que se mueve mientras habla: en quieto se ve la tercera (boca cerrada)
            return _disp(args[2], src)
    return {"k": "unknown", "text": (ast.get_source_segment(src, node) or "?")[:80]}


def parse_image_expr(expr: str) -> dict | None:
    """Convierte la expresión de un `image x = …` en un árbol. None si es una imagen suelta o no se lee."""
    text = expr.strip()
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None
    n = _disp(tree.body, text)
    return n if n["k"] != "unknown" or "(" in text else None


# ---- layeredimage -----------------------------------------------------------------------------

_LAYERED = re.compile(r"^(\s*)layeredimage\s+([^:]+):\s*$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def parse_layeredimages(text: str) -> list[dict]:
    """Lee los bloques `layeredimage` del texto de un .rpy (por sangría)."""
    lines = text.replace("\t", "    ").splitlines()
    out: list[dict] = []
    i = 0
    while i < len(lines):
        m = _LAYERED.match(lines[i])
        if not m:
            i += 1
            continue
        base = len(m.group(1))
        name = " ".join(m.group(2).split())
        line_no = i + 1
        j = i + 1
        block: list[str] = []
        while j < len(lines) and (not lines[j].strip() or _indent(lines[j]) > base):
            block.append(lines[j])
            j += 1
        out.append(_layered(name, line_no, block))
        i = j
    return out


def _layer_src(rest: list[str]) -> dict | None:
    """La imagen de un attribute/always: la primera línea con una cadena o expresión."""
    for ln in rest:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        s = s.split("#")[0].strip()
        for kw in ("image ", "xpos", "ypos", "pos ", "zoom", "anchor", "at ", "if_all", "if_any", "if_not", "when "):
            if s.startswith(kw):
                break
        else:
            try:
                tree = ast.parse(s, mode="eval")
            except SyntaxError:
                continue
            return _disp(tree.body, s)
    return None


def _layered(name: str, line: int, block: list[str]) -> dict:
    tag = name.split()[0]
    groups: list[dict] = []
    always: list[dict] = []
    cur: dict | None = None
    k = 0
    while k < len(block):
        raw = block[k]
        s = raw.strip()
        ind = _indent(raw)
        k += 1
        if not s or s.startswith("#"):
            continue
        # el cuerpo (más sangría) de esta línea
        body: list[str] = []
        while k < len(block) and (not block[k].strip() or _indent(block[k]) > ind):
            body.append(block[k])
            k += 1
        if s.startswith("always"):
            src = _layer_src(body) or _layer_src([s.split(":", 1)[1]] if ":" in s and s.split(":", 1)[1].strip() else [])
            if src:
                always.append(src)
        elif s.startswith("group "):
            gname = s[6:].split(":")[0].split()[0]
            cur = {"name": gname, "attrs": []}
            groups.append(cur)
            # los attribute de un group van con más sangría: ya vienen en `body`
            _attrs(cur, tag, body, gname)
        elif s.startswith("attribute "):
            if cur is None or ind <= 4:
                cur = {"name": "", "attrs": []}
                groups.append(cur)
            _attrs(cur, tag, [raw] + body, cur["name"], single=True)
    return {"name": name, "line": line, "groups": groups, "always": always}


def _attrs(group: dict, tag: str, body: list[str], gname: str, single: bool = False) -> None:
    k = 0
    while k < len(body):
        raw = body[k]
        s = raw.strip()
        ind = _indent(raw)
        k += 1
        if not s.startswith("attribute "):
            continue
        sub: list[str] = []
        while k < len(body) and (not body[k].strip() or _indent(body[k]) > ind):
            sub.append(body[k])
            k += 1
        head = s[len("attribute "):]
        inline = head.split(":", 1)[1].strip() if ":" in head else ""
        words = head.split(":")[0].split()
        if not words:
            continue
        aname = words[0]
        is_default = "default" in words[1:]
        src = _layer_src(([inline] if inline else []) + sub)
        if src is None and "null" in words[1:]:
            src = {"k": "null"}
        if src is None:
            # nombre automático de Ren'Py: tag_grupo_atributo o tag_atributo
            cands = [f"{tag}_{gname}_{aname}", f"{tag}_{aname}"] if gname else [f"{tag}_{aname}"]
            src = {"k": "switch", "cases": [{"cond": "True", "n": {"k": "ref", "name": c}} for c in cands], "auto": True}
        group["attrs"].append({"name": aname, "default": is_default, "n": src})


# ---- agrupar por personaje ----------------------------------------------------------------------

def _refs(node: dict, out_refs: set[str], out_files: set[str], out_conds: list[str]) -> None:
    k = node["k"]
    if k == "ref":
        out_refs.add(node["name"])
    elif k == "file":
        out_files.add(node["path"])
    elif k == "switch":
        for c in node["cases"]:
            out_conds.append(c["cond"])
            _refs(c["n"], out_refs, out_files, out_conds)
    elif k == "xform":
        _refs(node["n"], out_refs, out_files, out_conds)
    elif k == "comp":
        for ly in node["layers"]:
            _refs(ly["n"], out_refs, out_files, out_conds)


def build(defs: list[dict], image_files: list[str]) -> dict:
    """`defs`: [{name, file, line, node}] con node en formato de árbol (comp, switch o layered)."""
    by_name = {d["name"]: d for d in defs}
    deps: dict[str, tuple[set[str], set[str], list[str]]] = {}
    for d in defs:
        refs: set[str] = set()
        files: set[str] = set()
        conds: list[str] = []
        n = d["node"]
        if n["k"] == "layered":
            for a in n["always"]:
                _refs(a, refs, files, conds)
            for g in n["groups"]:
                for a in g["attrs"]:
                    _refs(a["n"], refs, files, conds)
        else:
            _refs(n, refs, files, conds)
        deps[d["name"]] = (refs, files, conds)

    referenced = {r for refs, _, _ in deps.values() for r in refs if r in by_name}
    # una imagen declarada es una "pose" (muñeco) si nadie la usa como parte
    roots = [d["name"] for d in defs if d["name"] not in referenced]

    def closure(name: str) -> tuple[set[str], set[str], list[str]]:
        seen: set[str] = set()
        files: set[str] = set()
        conds: list[str] = []
        stack = [name]
        while stack:
            cur = stack.pop()
            if cur in seen or cur not in deps:
                continue
            seen.add(cur)
            refs, fs, cs = deps[cur]
            files |= fs
            conds += cs
            stack += [r for r in refs if r in by_name]
        return seen, files, conds

    # Si las poses son imágenes sueltas con nombre tipo `gg_mad_1`, `gg_sad_2`, se agrupan por prefijo (`gg`).
    prefix_count: dict[str, int] = defaultdict(int)
    for root in roots:
        if " " not in root and "_" in root:
            prefix_count[root.split("_")[0]] += 1

    def group_of(root: str) -> str:
        tag = root.split()[0]
        if " " not in root and "_" in root and prefix_count[root.split("_")[0]] >= 3:
            return root.split("_")[0]
        return tag

    chars: dict[str, dict] = {}
    for root in roots:
        tag = group_of(root)
        c = chars.setdefault(tag, {"tag": tag, "dolls": [], "parts": set(), "files": set(), "conds": []})
        parts, files, conds = closure(root)
        c["dolls"].append(root)
        c["parts"] |= parts - {root}
        c["files"] |= files
        c["conds"] += conds

    out = []
    real = {f.lower(): f for f in image_files}
    for tag, c in chars.items():
        c["files"] = {real.get(f.lower().lstrip("/")) or real.get("images/" + f.lower().lstrip("/"), f) for f in c["files"]}
        variables: dict[str, list] = defaultdict(list)
        for cond in c["conds"]:
            m = _COND_EQ.match(cond)
            if not m:
                continue
            var = m.group(1)
            val: object
            if m.group(2) is not None:
                val = m.group(2)
            elif m.group(3) is not None:
                val = m.group(3)
            else:
                val = {"True": True, "False": False, "None": None}.get(m.group(4), None) if m.group(4) in ("True", "False", "None") else int(m.group(4))
            if val not in variables[var]:
                variables[var].append(val)
        # imágenes de la misma carpeta que no entran en ningún muñeco
        dirs = {f.rsplit("/", 1)[0].lower() for f in c["files"] if "/" in f}
        extras = sorted(f for f in image_files
                        if "/" in f and f.rsplit("/", 1)[0].lower() in dirs and f not in c["files"])
        out.append({
            "tag": tag,
            "dolls": sorted(c["dolls"]),
            "parts": sorted(c["parts"]),
            "vars": {k: v for k, v in variables.items()},
            "files": sorted(c["files"]),
            "extras": extras,
        })
    out.sort(key=lambda x: (-len(x["files"]), x["tag"]))
    return {"characters": out}


# ---- transforms propios (ATL) ---------------------------------------------------------------------

_TRANSFORM = re.compile(r"^(\s*)transform\s+([A-Za-z_]\w*)\s*(?:\([^)]*\))?\s*:\s*$")
_ATL_PROP = re.compile(
    r"\b(xpos|ypos|xanchor|yanchor|xalign|yalign|xcenter|ycenter|zoom|xzoom|yzoom|xsize|ysize)\s+(-?[\d.]+)(?![\w.])")
_ATL_PAIR = re.compile(r"\b(pos|anchor|align|center|xysize)\s+\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")
_ATL_STOP = ("linear", "ease", "easein", "easeout", "pause", "repeat", "block", "parallel", "choice", "time", "on ",
             "function", "contains", "warp", "circles", "spline", "event")


def parse_transforms(text: str) -> dict[str, dict[str, str]]:
    """Posición y escala que fijan los `transform nombre:` (solo las propiedades del principio, sin animaciones).

    Los valores quedan como texto: `0.5` es una fracción de la pantalla y `100` son píxeles.
    """
    lines = text.replace("\t", "    ").splitlines()
    out: dict[str, dict[str, str]] = {}
    i = 0
    while i < len(lines):
        m = _TRANSFORM.match(lines[i])
        if not m:
            i += 1
            continue
        base = len(m.group(1))
        name = m.group(2)
        props: dict[str, str] = {}
        j = i + 1
        stopped = False
        while j < len(lines) and (not lines[j].strip() or _indent(lines[j]) > base):
            t = lines[j].split("#")[0].strip()
            j += 1
            if not t or stopped:
                continue
            if t.startswith(_ATL_STOP):
                stopped = True
                continue
            for pm in _ATL_PROP.finditer(t):
                props[pm.group(1)] = pm.group(2)
            for pp in _ATL_PAIR.finditer(t):
                key, x, y = pp.groups()
                if key == "xysize":
                    props["xsize"], props["ysize"] = x, y
                else:
                    props["x" + key], props["y" + key] = x, y
            if "contains" in t:
                stopped = True
        if props:
            out[name] = props
        i = j
    return out


_ATL_IMAGE = re.compile(r"^(\s*)image\s+([\w ]+?)\s*:\s*(?:#.*)?$")
_ATL_DISP = re.compile(r"^(['\"])(.+?)\1(?:\s+with\s+.*)?$")


def parse_atl_images(text: str) -> dict[str, dict]:
    """`image x:` con bloque ATL (animaciones): primer cuadro + posición/escala del principio.

    Devuelve nombre → nodo `xform` (con `place` para las propiedades de posición).
    """
    lines = text.replace("\t", "    ").splitlines()
    out: dict[str, dict] = {}
    i = 0
    while i < len(lines):
        m = _ATL_IMAGE.match(lines[i])
        if not m:
            i += 1
            continue
        base = len(m.group(1))
        name = " ".join(m.group(2).split())
        props: dict[str, str] = {}
        first = None
        j = i + 1
        stopped = False
        while j < len(lines) and (not lines[j].strip() or _indent(lines[j]) > base):
            t = lines[j].split("#")[0].strip()
            j += 1
            if not t or stopped:
                continue
            d = _ATL_DISP.match(t)
            if d:
                if first is None:
                    first = d.group(2)
                continue
            if t.startswith(_ATL_STOP) or "contains" in t:
                # `choice:`, `on idle:`, `parallel:`, `block:` solo abren un bloque: la imagen viene adentro
                structural = re.match(r"(choice|on\s+\w+|parallel|block|contains)\b", t) is not None or "contains" in t
                stopped = first is not None or (t.startswith(_ATL_STOP) and not structural)
                continue
            for pm in _ATL_PROP.finditer(t):
                props.setdefault(pm.group(1), pm.group(2))
            for pp in _ATL_PAIR.finditer(t):
                key, x, y = pp.groups()
                if key != "xysize":
                    props.setdefault("x" + key, x)
                    props.setdefault("y" + key, y)
        if first:
            inner = {"k": "file", "path": first} if _is_file(first) else {"k": "ref", "name": " ".join(first.split())}
            node: dict = {"k": "xform", "n": inner}
            z = props.pop("zoom", None)
            if z:
                try:
                    node["zoom"] = float(z)
                except ValueError:
                    pass
            place = {k: v for k, v in props.items() if k not in ("xzoom", "yzoom", "alpha", "rotate")}
            if place:
                node["place"] = place
            out[name] = node
        i = j
    return out
