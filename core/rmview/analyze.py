"""Análisis de un juego completo → representación intermedia (IR) en JSON.

Pasos:
1. Leer los scripts: eventos de RPG Maker (`rmdata.py`) o `.rpy` / `.rpyc` de Ren'Py.
2. Recolectar definiciones: labels, menús, pantallas, personajes, variables, imágenes.
3. Construir el grafo de flujo (labels, decisiones, finales).
4. Recorrer cada label para sacar guion, diálogos, variables y assets usados.
5. Calcular finales, alcanzabilidad y estadísticas.
"""

from __future__ import annotations

import ast
import datetime
import re
import warnings
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from . import model as m
from . import pyexpr
from . import cfdata, gmdata, rmdata
from .loader import GameSource, classify, open_game
from . import sprites as spr
from .parser import parse_source
from .rpyc import RpycError, count_translations, read_rpyc
from .simulate import Simulator
from .textutil import interpolated_names, plain_text, word_count

_TL_BLOCK = re.compile(r"^\s*translate\s+\w+\s+(\w+)\s*:", re.M)
_TL_OLD = re.compile(r"^\s*old\s+[\"'`]", re.M)


def count_tl_text(text: str) -> tuple[int, int]:
    """(bloques de diálogo traducidos, strings traducidos) en un .rpy de tl/."""
    dialogue = sum(1 for mt in _TL_BLOCK.finditer(text) if mt.group(1) not in ("strings", "python", "style"))
    return dialogue, len(_TL_OLD.findall(text))

READING_WPM = 200
ENTRY_LABELS = ("start", "splashscreen", "before_main_menu", "main_menu", "after_load", "after_warp", "quit")
PALETTE = [
    "#e07a9a", "#6fb3e0", "#9be07a", "#e0b96f", "#b48ee0", "#6fe0c8", "#e08a6f", "#c8e06f",
    "#e06fd0", "#6f86e0", "#e0d46f", "#8fe0a0",
]


_SCREEN_RETURN = re.compile(r"""\bReturn\(\s*["']([^"']+)["']\s*\)""")
_CALL_SCREEN = re.compile(r"""^\s*([A-Za-z_][\w.]*)\s*=\s*renpy\.call_screen\s*\(\s*["'](\w+)["']""")


_POS_ALIAS = re.compile(r"==\s*['\"](\w+)['\"]\s*:\s*\n?\s*return\s+(\w+)\s*$", re.M)


# el código de los juegos usa "\d" en textos comunes: Python avisa al leerlo, sin importancia acá
warnings.filterwarnings("ignore", category=SyntaxWarning)


@dataclass(frozen=True)
class Pending:
    """Un punto del flujo que todavía no sabe a dónde sigue."""

    src: str
    conds: tuple = ()
    choice: str | None = None
    choice_id: str | None = None

    def with_cond(self, cond: str) -> "Pending":
        return Pending(self.src, self.conds + (cond,), self.choice, self.choice_id)


@dataclass
class LabelInfo:
    name: str
    stmt: m.Label
    file: str
    container: list
    index: int
    top_level: bool
    # bloques que lo contienen (de adentro hacia afuera): al terminar el bloque se sigue después del padre
    outer: tuple = ()


def _children(st: m.Stmt) -> list[list[m.Stmt]]:
    if isinstance(st, (m.Label, m.Init, m.While)):
        return [st.block]
    if isinstance(st, m.If):
        return [e.block for e in st.entries]
    if isinstance(st, m.Menu):
        return [c.block for c in st.choices]
    return []


def _dedupe(items: list[Pending]) -> list[Pending]:
    """Junta los caminos que vuelven a encontrarse.

    Dos puntos pendientes con el mismo origen (y la misma opción) son el mismo camino
    que se separó en un `if` y se volvió a unir: se quedan solo con las condiciones que
    comparten. Sin esto, cada `if` sin `else` duplicaba los caminos (2^n con n ifs seguidos).
    """
    groups: dict[tuple, tuple] = {}
    for p in items:
        key = (p.src, p.choice, p.choice_id)
        prev = groups.get(key)
        if prev is None:
            groups[key] = p.conds
        else:
            n = 0
            while n < len(prev) and n < len(p.conds) and prev[n] == p.conds[n]:
                n += 1
            groups[key] = prev[:n]
    return [Pending(src, conds, choice, cid) for (src, choice, cid), conds in groups.items()]


def _max_line(stmts: list[m.Stmt]) -> int:
    best = 0
    for st in stmts:
        best = max(best, st.line)
        for child in _children(st):
            best = max(best, _max_line(child))
    return best


def _string_value(expr: str) -> str:
    try:
        tree = ast.parse(expr.strip(), mode="eval").body
    except SyntaxError:
        return expr
    if isinstance(tree, ast.Constant) and isinstance(tree.value, str):
        return tree.value
    if isinstance(tree, ast.Call) and tree.args and isinstance(tree.args[0], ast.Constant):
        if pyexpr.dotted(tree.func) in ("_", "__"):
            return str(tree.args[0].value)
    return expr


def _short(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


NO_GAME_MESSAGE = ("No se encontró ningún juego relacionado o similar: busqué Ren'Py, RPG Maker, GameMaker y Clickteam Fusion "
                   "y no hay nada de eso en esta carpeta o archivo.")


class Analyzer:
    def __init__(self, src: GameSource):
        self.src = src
        self.warnings: list[dict] = []
        self.screen_vars: dict[str, str] = {}
        self.shown_screens: dict[str, list[str]] = {}
        self.screen_resolved: dict[tuple, str] = {}  # (archivo, línea) de saltos que resuelve una pantalla
        self.files: list[dict] = []
        self.top_lists: set[int] = set()
        self.labels: dict[str, LabelInfo] = {}
        self.menu_ids: dict[int, str] = {}
        self.aliases: dict[str, str] = {}
        self.menus: dict[str, dict] = {}
        self.screens: dict[str, m.Screen] = {}
        self.characters: dict[str, dict] = {}
        self.defines: dict[str, m.Define] = {}
        self.defaults: list[m.Default] = []
        self.image_defs: list[m.ImageDef] = []
        self.meta: dict[str, str] = {}
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple, dict] = {}
        self.returns: dict[str, set] = defaultdict(set)
        self.missing_reported: set[str] = set()
        self.choice_continues: set[str] = set()
        # contenido
        self.dialogue: list[dict] = []
        self.bodies: dict[str, list] = {}
        self.label_stats: dict[str, dict] = defaultdict(lambda: {"lines": 0, "words": 0, "speakers": Counter(), "menus": 0})
        self.vars: dict[str, dict] = {}
        self.raw_reads: list[tuple[str, dict]] = []
        self.image_uses: dict[str, dict] = {}
        self.audio_uses: dict[str, dict] = {}
        self._last_speaker: str | None = None
        self.total_words = 0

    # ------------------------------------------------------------------ util
    def warn(self, message: str, level: str = "warning", file: str | None = None, line: int | None = None) -> None:
        self.warnings.append({"level": level, "message": message, "file": file, "line": line})

    def add_node(self, nid: str, **data) -> dict:
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, **data}
        return self.nodes[nid]

    def emit(self, pend: list[Pending], target: str, etype: str) -> None:
        for p in pend:
            key = (p.src, target, etype, p.conds, p.choice_id)
            if key not in self.edges:
                self.edges[key] = {
                    "id": f"e{len(self.edges)}",
                    "source": p.src,
                    "target": target,
                    "type": etype,
                    "conds": list(p.conds),
                    "choice": p.choice,
                    "choice_id": p.choice_id,
                }

    # ------------------------------------------------------------- 1. parse
    def parse_all(self) -> None:
        all_files = self.src.files()
        self.kinds = {f: classify(f) for f in all_files}
        self.rm: dict | None = None
        self.gm: dict | None = None
        self.cf: dict | None = None
        if self.src.engine == "clickteam":
            self.parse_clickteam()
            return
        if self.src.engine == "rpgmaker":
            self.parse_rpgmaker()
            return
        if self.src.engine == "gamemaker":
            self.parse_gamemaker()
            return
        self.tl_files = [f for f in all_files if f.startswith("tl/")]
        scripts = [f for f in all_files if not f.startswith("tl/")]
        rpy = [f for f in scripts if self.kinds[f] == "rpy"]
        for f in rpy:
            try:
                text, enc_warn = self.src.read_text(f)
            except Exception as exc:  # archivo ilegible
                self.warn(f"No se pudo leer: {exc}", "error", f)
                continue
            if enc_warn:
                self.warn(enc_warn, "info", f)
            stmts, warns = parse_source(text, f)
            self.warnings += warns
            self.top_lists.add(id(stmts))
            self.files.append({
                "path": f, "stmts": stmts, "lines": text.count("\n") + 1, "size": self.src.size(f),
                "compiled": False, "archive": self.src.archived_in(f),
            })

        # Scripts compilados sin su .rpy: se leen desde el AST del .rpyc.
        rpy_set = {f[:-4] for f in rpy}
        rpyc = [f for f in scripts if self.kinds[f] == "rpyc"]
        self.compiled = []
        self.compiled_failed = []
        for f in rpyc:
            if f[:-5] in rpy_set:
                continue
            try:
                stmts, warns = read_rpyc(self.src.read_bytes(f), f)
            except (RpycError, OSError) as exc:
                self.compiled_failed.append(f)
                self.warn(f"No se pudo leer el script compilado: {exc}", "error", f)
                continue
            self.warnings += warns
            self.top_lists.add(id(stmts))
            self.compiled.append(f)
            self.files.append({
                "path": f, "stmts": stmts, "lines": _max_line(stmts), "size": self.src.size(f),
                "compiled": True, "archive": self.src.archived_in(f),
            })
        self.files.sort(key=lambda x: x["path"])

        self.warnings += self.src.archive_warnings
        self.archives = self.src.archives
        ok_archives = [a for a in self.archives if a["ok"]]
        if ok_archives:
            self.warn(
                f"Se abrieron {len(ok_archives)} archivos .rpa con {sum(a['files'] for a in ok_archives)} archivos adentro: "
                + ", ".join(f"{a['path']} ({a['version']})" for a in ok_archives[:5]),
                "info",
            )
        if self.compiled:
            self.warn(f"{len(self.compiled)} scripts se leyeron desde archivos compilados (.rpyc). "
                      "Los números de línea son los del código original.", "info")
        if not self.files and not self.compiled_failed and not self.archives:
            # no es de ningún motor conocido: se avisa en vez de mostrar un análisis vacío de Ren'Py
            raise ValueError(NO_GAME_MESSAGE)
        elif not self.files:
            self.warn("No se pudo leer ningún script del juego.", "error")

    def parse_rpgmaker(self) -> None:
        self.tl_files = []
        self.compiled, self.compiled_failed = [], []
        self.archives = self.src.archives  # Game.rgssad de XP / VX / VX Ace
        self.warnings += self.src.archive_warnings
        self.rm = rmdata.convert(self.src)
        self.warnings += self.rm["warnings"]
        ok = [a for a in self.archives if a["ok"]]
        if ok:
            self.warn(f"Se abrió {', '.join(a['path'] for a in ok)} con {sum(a['files'] for a in ok)} archivos adentro "
                      "(se leen y descifran en memoria).", "info")
        for f in self.rm["files"]:
            stmts = f["stmts"]
            self.top_lists.add(id(stmts))
            self.files.append({
                "path": f["path"], "stmts": stmts, "lines": _max_line(stmts), "size": self.src.size(f["path"]),
                "compiled": False, "archive": self.src.archived_in(f["path"]), "title": f.get("title"),
            })
        if self.rm["meta"].get("name"):
            self.meta["config.name"] = self.rm["meta"]["name"]
        if not self.files:
            self.warn("No se encontraron mapas ni eventos en este juego.", "error")

    def parse_clickteam(self) -> None:
        """Clickteam Fusion: datos del juego (frames, imágenes). Los eventos todavía no se traducen al modelo del
        visor, así que no hay guion, decisiones ni rutas."""
        self.tl_files = []
        self.compiled, self.compiled_failed = [], []
        self.archives = []
        cf = self.src.cf
        if cf is None:
            self.warn(self.src.cf_error or "No se pudo leer el juego de Clickteam Fusion", "error")
            return
        self.cf = cf.summary()
        for w in cf.warnings:
            self.warn(w, "warning", cf.path)
        if self.cf["name"]:
            self.meta["config.name"] = self.cf["name"]
        try:
            conv = cfdata.convert(cf)
        except Exception as exc:  # noqa: BLE001 - si la traducción falla, el resto del juego se sigue viendo
            self.warn(f"No se pudieron traducir los eventos del juego: {exc}", "warning", cf.path)
            return
        self.warnings += conv["warnings"]
        for f in conv["files"]:
            stmts = f["stmts"]
            self.top_lists.add(id(stmts))
            self.files.append({"path": f["path"], "stmts": stmts, "lines": _max_line(stmts), "size": 0,
                               "compiled": True, "archive": None, "title": f.get("title")})
        self.warn("Clickteam Fusion: los eventos se traducen al modelo del visor (saltos de frame, textos, contadores y "
                  "opciones por clic en zonas). Qué es cada condición y acción se dedujo de juegos reales y no cubre "
                  "todas: las que no se reconocen salen como tipo/número.", "info", cf.path)

    def parse_gamemaker(self) -> None:
        """GameMaker: los datos del data.win o del proyecto (assets, rooms, objetos) y el código GML traducido al
        modelo del visor (`gmdata`): flujo entre rooms, variables, guion y personajes."""
        self.tl_files = []
        self.compiled, self.compiled_failed = [], []
        self.archives = []
        gm = self.src.gm
        if gm is None:
            self.warn(self.src.gm_error or "No se pudo leer el juego de GameMaker", "error")
            return
        self.gm = gm.summary()
        for w in gm.warnings:
            self.warn(w, "warning", gm.path)
        if self.gm["name"]:
            self.meta["config.name"] = self.gm["name"]
        c = self.gm["counts"]
        if self.gm["yyc"]:
            self.warn("El juego está compilado con YYC (a código nativo): el data.win no trae el código GML, "
                      "así que solo se pueden ver los assets, las rooms y los objetos.", "info", gm.path)
        elif c["code"] and gm.kind == "project":
            self.warn(f"Es un proyecto fuente: sus {c['code']} archivos de código GML (.gml) se ven tal cual en la "
                      "pestaña Código.", "info", gm.path)
        elif self.gm.get("code_error"):
            self.warn(f"No se pudo leer el código del juego: {self.gm['code_error']}. Se muestran los assets, las "
                      "rooms y los objetos.", "warning", gm.path)
        elif c["code"]:
            self.warn(f"El código GML se reconstruye a partir del bytecode del data.win ({c['code']} bloques) y se ve "
                      "en la pestaña Código. Es una reconstrucción: los nombres de las variables locales y la "
                      "estructura son los originales, pero se pierden los comentarios, las constantes (`vk_left` "
                      "aparece como 37) y los nombres de los parámetros (`argument0`). Lo que no se pudo "
                      "reconstruir queda marcado con un comentario, nunca se inventa.", "info", gm.path)
        missing = [t["external"] for t in self.gm["textures"] if t["external"] and t["external"].startswith("#")]
        if missing:
            self.warn(f"{len(missing)} texturas externas sin archivo conocido: sus sprites no se pueden mostrar.",
                      "warning", gm.path)
        lost = [s["name"] for s in self.gm["sounds"] if not s["file"]]
        if lost:
            self.warn(f"{len(lost)} sonidos no se encontraron (archivos externos que faltan o grupos de audio "
                      f"que no se pudieron leer): {', '.join(lost[:8])}{'…' if len(lost) > 8 else ''}",
                      "warning", gm.path)
        if self.gm["yyc"] or self.gm.get("code_error") or not c["code"]:
            return
        try:
            conv = gmdata.convert(gm)
        except Exception as exc:  # noqa: BLE001 - si la traducción falla, el resto del juego se sigue viendo
            self.warn(f"No se pudo traducir el código del juego: {exc}", "warning", gm.path)
            return
        self.warnings += conv["warnings"]
        self.gm["dialog"] = conv["dialog"]
        for f in conv["files"]:
            stmts = f["stmts"]
            self.top_lists.add(id(stmts))
            self.files.append({"path": f["path"], "stmts": stmts, "lines": _max_line(stmts), "size": 0,
                               "compiled": gm.kind != "project", "archive": None, "title": f.get("title")})

    # ----------------------------------------------------------- 2. collect
    def collect(self) -> None:
        for f in self.files:
            self._collect_list(f["stmts"], top=True)

    def _collect_list(self, stmts: list[m.Stmt], top: bool = False, outer: tuple = ()) -> None:
        for idx, st in enumerate(stmts):
            if isinstance(st, m.Label):
                if st.name in self.labels:
                    prev = self.labels[st.name]
                    self.warn(f"Label '{st.name}' definida dos veces (antes en {prev.file}:{prev.stmt.line})",
                              "warning", st.file, st.line)
                self.labels[st.name] = LabelInfo(st.name, st, st.file, stmts, idx, top, outer)
            elif isinstance(st, m.Menu):
                mid = f"menu:{st.file}:{st.line}"
                self.menu_ids[id(st)] = mid
                if st.name:
                    self.aliases[st.name] = mid
            elif isinstance(st, m.Screen):
                self.screens[st.name] = st
            elif isinstance(st, m.Define):
                self._collect_define(st)
            elif isinstance(st, m.Default):
                self.defaults.append(st)
            elif isinstance(st, m.ImageDef):
                self.image_defs.append(st)
            elif isinstance(st, m.Python):
                for name, expr in pyexpr.character_assignments(st.code):
                    info = pyexpr.character_info(expr)
                    if info:
                        self._add_character(name, info, st)
            # dentro de un if o una opción de menú, al terminar el bloque se sigue después (como al jugar)
            inner = ((stmts, idx), *outer) if isinstance(st, (m.If, m.Menu)) else ()
            for child in _children(st):
                self._collect_list(child, outer=inner)

    def _collect_define(self, st: m.Define) -> None:
        info = pyexpr.character_info(st.expr)
        if info:
            self._add_character(st.name, info, st)
            return
        if st.name in ("config.name", "config.version", "build.name", "config.window_title"):
            self.meta[st.name] = _string_value(st.expr)
        self.defines[st.name] = st

    def _add_character(self, cid: str, info: dict, st: m.Stmt) -> None:
        name = info["name"]
        if name is None:
            name = "Narrador" if cid == "narrator" else f"{cid} (narración)"
        else:
            name = plain_text(name).strip() or name  # "{color=#c00}Officer" → "Officer"
        self.characters[cid] = {
            "id": cid, "name": name, "color": info["color"], "image": info["image"], "kind": info["kind"],
            "defined": True, "literal": False, "file": st.file, "line": st.line,
            "lines": 0, "words": 0, "labels": Counter(), "first": None,
        }

    def _ensure_character(self, cid: str, name: str, literal: bool = False) -> dict:
        if cid not in self.characters:
            self.characters[cid] = {
                "id": cid, "name": name, "color": None, "image": None, "kind": "adv",
                "defined": False, "literal": literal, "file": None, "line": None,
                "lines": 0, "words": 0, "labels": Counter(), "first": None,
            }
        return self.characters[cid]

    # -------------------------------------------------------------- 3. flow
    def resolve_name(self, name: str, ctx: str | None = None) -> str:
        if name in self.aliases:
            return self.aliases[name]
        if name in self.labels:
            return name
        nid = f"missing:{name}"
        parent = self.labels.get(ctx) if ctx else None
        self.add_node(nid, kind="missing", label=name, file=parent.file if parent else None, parent=ctx)
        if name not in self.missing_reported:
            self.missing_reported.add(name)
            self.warn(f"Salto a una label que no existe: '{name}'", "warning",
                      parent.file if parent else None, parent.stmt.line if parent else None)
        return nid

    def resolve_target(self, st: m.Jump | m.Call, ctx: str) -> str:
        screen = self.screen_resolved.get((st.file, st.line))
        if screen:
            return f"lo que elija en la pantalla {screen}"
        if st.expression:
            lit = pyexpr.literal_string(st.target)
            if lit:
                return self.resolve_name(lit, ctx)
            nid = f"dyn:{st.file}:{st.line}"
            if nid not in self.nodes:
                self.add_node(nid, kind="dynamic", label=_short(st.target, 40), title=st.target,
                              file=st.file, line=st.line, parent=ctx)
                self.warn(f"Salto dinámico (`{_short(st.target, 40)}`): el destino se decide al jugar",
                          "info", st.file, st.line)
            return nid
        return self.resolve_name(st.target, ctx)

    def add_return(self, pend: list[Pending], ctx: str, reason: str) -> None:
        if reason == "end":
            nid = f"end:{ctx}"
            self.add_node(nid, kind="end", label="Fin", file=self.labels[ctx].file if ctx in self.labels else None,
                          parent=ctx)
            self.emit(pend, nid, "end")
        else:
            nid = f"ret:{ctx}"
            self.add_node(nid, kind="return", label="return",
                          file=self.labels[ctx].file if ctx in self.labels else None, parent=ctx)
            self.emit(pend, nid, "return")
        self.returns[ctx].add(reason)

    def screen_edges(self, pend: list[Pending], screen: str) -> None:
        sc = self.screens.get(screen)
        if sc is None:
            return
        refs = self.screen_refs_of(sc.source)
        sp = [p.with_cond(f"pantalla {screen}") for p in pend]
        for t in refs["jump"]:
            self.emit(sp, self.resolve_name(t), "screen")
        for t in refs["call"]:
            self.emit(sp, self.resolve_name(t), "call")

    def build_flow(self) -> None:
        for name, li in self.labels.items():
            node = self.add_node(name, kind="label", label=name, file=li.file, line=li.stmt.line)
            if li.stmt.title:
                node["title"] = li.stmt.title
            if li.stmt.kind:
                node["rm"] = li.stmt.kind
        for name, li in self.labels.items():
            self.shown_screens = {}
            self.screen_vars = {}  # variable -> pantalla de la que salió su valor (por label)
            out = self.walk(li.stmt.block, [Pending(name)], name)
            if out:
                out = self.walk(li.container[li.index + 1:], out, name)
            for cont, idx in li.outer:
                if not out:
                    break
                out = self.walk(cont[idx + 1:], out, name)
            if out:
                self.add_return(out, name, "eof" if li.top_level else "return")

    def walk(self, seq: list[m.Stmt], pend: list[Pending], ctx: str) -> list[Pending]:
        for st in seq:
            if not pend:
                return []
            if isinstance(st, m.Label):
                self.emit(pend, st.name, "fallthrough")
                return []
            if isinstance(st, m.Jump):
                if not self.screen_jump(st, pend, ctx, "jump"):
                    self.emit(pend, self.resolve_target(st, ctx), "jump")
                return []
            if isinstance(st, m.Call):
                if not self.screen_jump(st, pend, ctx, "call"):
                    self.emit(pend, self.resolve_target(st, ctx), "call")
            elif isinstance(st, m.Return):
                self.add_return(pend, ctx, "return")
                return []
            elif isinstance(st, m.If):
                out: list[Pending] = []
                has_else = False
                for e in st.entries:
                    if e.condition is None:
                        has_else = True
                    cond = e.condition if e.condition is not None else "else"
                    out += self.walk(e.block, [p.with_cond(cond) for p in pend], ctx)
                if not has_else:
                    out += pend
                pend = _dedupe(out)
            elif isinstance(st, m.While):
                body = self.walk(st.block, [p.with_cond(f"mientras {st.condition}") for p in pend], ctx)
                pend = _dedupe(pend + body)
            elif isinstance(st, m.Menu):
                mid = self.menu_ids[id(st)]
                self.add_node(mid, kind="menu", label="Decisión", file=st.file, line=st.line, parent=ctx)
                self.emit(pend, mid, "menu")
                out = []
                for idx, ch in enumerate(st.choices):
                    p = Pending(mid, (ch.condition,) if ch.condition else (), ch.text, f"{mid}#{idx}")
                    out += self.walk(ch.block, [p], ctx)
                # Varias opciones que siguen de largo después del menú se juntan
                # en una sola arista "continúa", para no multiplicar el grafo.
                fall = [p for p in out if p.src == mid]
                if len({p.choice_id for p in fall}) > 1:
                    self.choice_continues.update(p.choice_id for p in fall)
                    out = [p for p in out if p.src != mid] + [Pending(mid)]
                pend = _dedupe(out)
            elif isinstance(st, m.Python):
                if st.init:
                    continue
                mcs = _CALL_SCREEN.match(st.code)
                if mcs:
                    self.screen_vars[mcs.group(1)] = mcs.group(2)
                refs = pyexpr.label_refs(st.code)
                for t in refs["call"]:
                    self.emit(pend, self.resolve_name(t, ctx), "call")
                shown = pyexpr.screen_refs(st.code)
                for sc in shown:
                    self.screen_edges(pend, sc)
                    self.shown_screens.setdefault(ctx, []).append(sc)
                # `renpy.show_screen("x")` + `ui.interact()`: la label espera a la pantalla; si la pantalla
                # solo se abandona con Jump(), el flujo nunca sigue de largo.
                if re.search(r"ui\.interact\s*\(|renpy\.call_screen\s*\(", st.code):
                    waits = shown + self.shown_screens.get(ctx, [])
                    if any(self.screen_never_returns(sc) for sc in waits):
                        return []
                if refs["jump"]:
                    for t in refs["jump"]:
                        self.emit(pend, self.resolve_name(t, ctx), "jump")
                    return []
                if pyexpr.ends_game(st.code):
                    self.add_return(pend, ctx, "end")
                    return []
            elif isinstance(st, m.CallScreen):
                self.screen_edges(pend, st.screen)
                if not st.show_only:
                    if self.screen_never_returns(st.screen):
                        return []  # solo se sale de la pantalla saltando a otra label
                    self.screen_vars["_return"] = st.screen
        return pend

    def screen_refs_of(self, source: str) -> dict[str, list[str]]:
        """Saltos y calls de una pantalla, incluidas las acciones propias (`jump_label="x"`) que apuntan a labels reales."""
        refs = pyexpr.label_refs(source)
        extra = [t for t in pyexpr.loose_label_refs(source) if t in self.labels and t not in refs["jump"]]
        return {"jump": refs["jump"] + list(dict.fromkeys(extra)), "call": refs["call"]}

    def screen_never_returns(self, screen: str) -> bool:
        """Una pantalla llamada sigue de largo solo con Return(): si solo tiene Jump(), nunca vuelve."""
        sc = self.screens.get(screen)
        if sc is None:
            return False
        refs = self.screen_refs_of(sc.source)
        return bool(refs["jump"]) and not re.search(r"\bReturn\s*\(", sc.source)

    def screen_jump(self, st: m.Jump | m.Call, pend: list[Pending], ctx: str, kind: str) -> bool:
        """`jump expression destino` donde destino salió de una pantalla con Return("label")."""
        if not st.expression:
            return False
        screen = self.screen_vars.get(st.target.strip())
        sc = self.screens.get(screen) if screen else None
        targets = list(dict.fromkeys(_SCREEN_RETURN.findall(sc.source))) if sc else []
        targets = [t for t in targets if t in self.labels]
        if not targets:
            return False
        sp = [p.with_cond(f"pantalla {screen}") for p in pend]
        for t in targets:
            self.emit(sp, t, "screen" if kind == "jump" else "call")
        self.screen_resolved[(st.file, st.line)] = screen
        return True

    # ------------------------------------------------------- 4. contenido
    def collect_content(self) -> None:
        for d in self.defaults:
            name = d.name[6:] if d.name.startswith("store.") else d.name
            v = self._ensure_var(name, "persistent" if name.startswith("persistent.") else "default")
            v.update(default=d.expr, file=d.file, line=d.line)
            if d.title:
                v["title"] = d.title
        for name, li in self.labels.items():
            self._last_speaker = None
            self.bodies[name] = self.body(li.stmt.block, name, None)

    def _ensure_var(self, name: str, kind: str) -> dict:
        if name not in self.vars:
            self.vars[name] = {"name": name, "kind": kind, "default": None, "file": None, "line": None,
                               "writes": [], "reads": []}
        return self.vars[name]

    def speaker_id(self, st: m.Say) -> str:
        if st.who_literal:
            cid = "lit:" + st.who
            self._ensure_character(cid, st.who, literal=True)
        elif st.who is None or st.who in ("narrator", "centered", "vcentered"):
            cid = "narrator"
            if cid not in self.characters:
                self._ensure_character(cid, "Narrador")
                self.characters[cid]["defined"] = True
        elif st.who == "extend":
            cid = self._last_speaker or "narrator"
            self._ensure_character(cid, "Narrador")
        elif st.who in self.characters:
            cid = st.who
        else:
            cid = st.who
            self._ensure_character(cid, st.who)
        if st.who != "extend":
            self._last_speaker = cid
        return cid

    def add_say(self, st: m.Say, label: str, choice_id: str | None, kind: str = "say") -> dict:
        cid = self.speaker_id(st)
        words = word_count(st.text)
        ch = self.characters[cid]
        ch["lines"] += 1
        ch["words"] += words
        ch["labels"][label] += 1
        if ch["first"] is None:
            ch["first"] = {"label": label, "file": st.file, "line": st.line}
        ls = self.label_stats[label]
        ls["lines"] += 1
        ls["words"] += words
        ls["speakers"][cid] += 1
        self.total_words += words
        entry = {"label": label, "file": st.file, "line": st.line, "who": cid, "text": st.text, "kind": kind}
        self.dialogue.append(entry)
        for name in interpolated_names(st.text):
            self.raw_reads.append((name, {"label": label, "file": st.file, "line": st.line,
                                          "expr": f"[{name}]", "via": "texto"}))
        return entry

    def _reads(self, expr: str | None, label: str, file: str, line: int, via: str) -> None:
        if not expr:
            return
        for name in pyexpr.reads(expr):
            self.raw_reads.append((name, {"label": label, "file": file, "line": line, "expr": expr, "via": via}))

    def _writes(self, st: m.Python, label: str, choice_id: str | None) -> None:
        for name, op, expr in pyexpr.assignments(st.code):
            kind = "persistent" if name.startswith("persistent.") else "implicit"
            v = self._ensure_var(name, kind)
            v["writes"].append({"label": label, "file": st.file, "line": st.line, "expr": expr, "op": op,
                                "choice_id": choice_id})
            if choice_id:
                mid, idx = choice_id.rsplit("#", 1)
                menu = self.menus.get(mid)
                if menu:
                    menu["choices"][int(idx)]["effects"].append(expr)

    def body(self, stmts: list[m.Stmt], label: str, choice_id: str | None) -> list[dict]:
        out: list[dict] = []
        for st in stmts:
            if isinstance(st, m.Say):
                e = self.add_say(st, label, choice_id)
                out.append({"t": "say", "line": st.line, "who": e["who"], "text": st.text,
                            "attrs": st.attributes or None, **({"face": st.face} if st.face else {})})
            elif isinstance(st, m.Menu):
                out.append(self._menu_body(st, label))
            elif isinstance(st, m.If):
                branches = []
                for e in st.entries:
                    self._reads(e.condition, label, st.file, e.line, "condición")
                    branches.append({"cond": e.condition, "line": e.line,
                                     "body": self.body(e.block, label, choice_id)})
                out.append({"t": "if", "line": st.line, "branches": branches})
            elif isinstance(st, m.While):
                self._reads(st.condition, label, st.file, st.line, "condición")
                out.append({"t": "while", "line": st.line, "cond": st.condition,
                            "body": self.body(st.block, label, choice_id)})
            elif isinstance(st, (m.Jump, m.Call)):
                target = self.resolve_target(st, label)
                out.append({"t": "jump" if isinstance(st, m.Jump) else "call", "line": st.line,
                            "target": target, "text": st.target, "dynamic": st.expression})
            elif isinstance(st, m.CallScreen):
                out.append({"t": "screen", "line": st.line, "screen": st.screen, "show": st.show_only})
            elif isinstance(st, m.Return):
                out.append({"t": "return", "line": st.line, "expr": st.expr})
            elif isinstance(st, m.ShowImage):
                self._image_use(st, label)
                out.append({"t": st.action, "line": st.line, "image": st.image, "at": st.at, "with": st.with_,
                            "layer": st.layer, "tag": st.tag, "zorder": self._zorder(st.zorder)})
            elif isinstance(st, m.Audio):
                self._audio_use(st, label)
                out.append({"t": "audio", "line": st.line, "action": st.action, "channel": st.channel,
                            "file": st.sound})
            elif isinstance(st, m.Python):
                if not st.init:
                    self._writes(st, label, choice_id)
                    out.append({"t": "python", "line": st.line, "code": st.code})
            elif isinstance(st, m.Label):
                out.append({"t": "label", "line": st.line, "name": st.name})
            elif isinstance(st, m.With):
                out.append({"t": "with", "line": st.line, "expr": st.expr})
            elif isinstance(st, m.Other):
                out.append({"t": "other", "line": st.line, "text": st.text})
        return out

    def _menu_body(self, st: m.Menu, label: str) -> dict:
        mid = self.menu_ids[id(st)]
        if st.kind != "map":
            self.label_stats[label]["menus"] += 1
        captions = []
        is_map = st.kind == "map"
        info = {"id": mid, "name": st.name, "label": label, "file": st.file, "line": st.line,
                "caption": None, "set_var": st.set_var, "kind": st.kind, "choices": []}
        self.menus[mid] = info
        for c in st.captions:
            e = self.add_say(c, label, None, "caption")
            captions.append({"t": "say", "line": c.line, "who": e["who"], "text": c.text,
                             **({"face": c.face} if getattr(c, "face", None) else {})})
        if captions:
            info["caption"] = {"who": captions[-1]["who"], "text": captions[-1]["text"]}
        node = self.nodes.get(mid)
        if node is not None:
            node["label"] = _short(info["caption"]["text"], 40) if info["caption"] else (
                "Explorar" if is_map else (st.name or "Decisión"))
            node["title"] = info["caption"]["text"] if info["caption"] else None
        choices_out = []
        for idx, ch in enumerate(st.choices):
            cid = f"{mid}#{idx}"
            info["choices"].append({"id": cid, "index": idx, "text": ch.text, "condition": ch.condition,
                                    "line": ch.line, "effects": [], "targets": [],
                                    **({"ref": ch.ref} if ch.ref else {})})
            if not is_map:  # las opciones de "explorar el mapa" no son texto del juego
                words = word_count(ch.text)
                self.total_words += words
                self.label_stats[label]["words"] += words
                self.dialogue.append({"label": label, "file": st.file, "line": ch.line, "who": None,
                                      "text": ch.text, "kind": "choice", "choice_id": cid})
            self._reads(ch.condition, label, st.file, ch.line, "opción")
            self._last_speaker = None
            body = self.body(ch.block, label, cid)
            choices_out.append({"id": cid, "text": ch.text, "cond": ch.condition, "line": ch.line, "body": body,
                                **({"ref": ch.ref} if ch.ref else {})})
        return {"t": "menu", "id": mid, "line": st.line, "name": st.name, "captions": captions,
                **({"kind": st.kind} if is_map else {}), "choices": choices_out}

    def _zorder(self, z: str | None) -> int | None:
        """`zorder -1` o `zorder z_sprite` (un define con un número) → número; None si no se puede."""
        if not z:
            return None
        try:
            return int(z)
        except ValueError:
            pass
        d = self.defines.get(z)
        if d is not None and d.expr:
            try:
                return int(d.expr.strip())
            except ValueError:
                return None
        return None

    def _image_use(self, st: m.ShowImage, label: str) -> None:
        if st.action == "hide" or not st.image:
            return
        parts = st.image.split()
        tag = parts[0]
        u = self.image_uses.setdefault(tag, {"tag": tag, "count": 0, "variants": Counter(), "labels": Counter(),
                                             "scene": 0})
        u["count"] += 1
        if st.action == "scene":
            u["scene"] += 1
        u["variants"][" ".join(parts[1:]) or "(base)"] += 1
        u["labels"][label] += 1

    def _audio_use(self, st: m.Audio, label: str) -> None:
        if st.action == "stop" or not st.sound:
            return
        name = pyexpr.literal_string(st.sound) or st.sound
        u = self.audio_uses.setdefault(name, {"file": name, "channel": st.channel, "count": 0, "labels": Counter()})
        u["count"] += 1
        u["labels"][label] += 1

    def finalize_variables(self) -> None:
        for name, loc in self.raw_reads:
            if name in self.vars:
                self.vars[name]["reads"].append(loc)
            elif name in self.defines and pyexpr.is_tracked(name):
                d = self.defines[name]
                v = self._ensure_var(name, "define")
                v.update(default=d.expr, file=d.file, line=d.line)
                v["reads"].append(loc)

    # ----------------------------------------------- 5. finales y alcance
    def endings_and_reach(self) -> None:
        adj: dict[str, list[dict]] = defaultdict(list)
        for e in self.edges.values():
            adj[e["source"]].append(e)

        def bfs(starts, include_call: bool) -> set[str]:
            seen = {s for s in starts if s in self.nodes}
            q = deque(seen)
            while q:
                n = q.popleft()
                for e in adj[n]:
                    if e["type"] == "call" and not include_call:
                        continue
                    if e["target"] not in seen:
                        seen.add(e["target"])
                        q.append(e["target"])
            return seen

        self.call_targets = {e["target"] for e in self.edges.values() if e["type"] == "call"}
        screen_refs = set()
        for sc in self.screens.values():
            refs = self.screen_refs_of(sc.source)
            screen_refs.update(r for r in refs["jump"] + refs["call"] if r in self.labels)
        entries = [x for x in ENTRY_LABELS if x in self.labels] + sorted(screen_refs)
        main = bfs(["start"], False)
        called = bfs(self.call_targets, False)
        # splashscreen, main_menu, after_load...: Ren'Py las llama y al volver sigue el motor.
        engine = bfs([x for x in ENTRY_LABELS if x != "start" and x in self.labels], False)
        self.reachable = bfs(entries, True)
        self.has_start = "start" in self.labels
        if not self.has_start and self.labels:
            self.warn("No hay label 'start': no se puede saber por dónde empieza el juego.", "warning")
        if len(self.labels) >= 5 and self.total_words < 30 and self.src.engine != "gamemaker":
            # algunos juegos leen la historia de archivos propios (story.txt, .json) con su propio intérprete
            data = [f for f in self.kinds if f.lower().endswith((".txt", ".json", ".csv", ".yaml", ".xml"))
                    and not f.startswith(("tl/", "gui/", "python-packages/", "cache/"))]
            extra = f" Archivos que podrían tenerla: {', '.join(data[:4])}." if data else ""
            self.warn("Casi no hay diálogos en los scripts: el juego probablemente arma la historia con código "
                      f"propio o la lee de otros archivos, y eso no se puede seguir.{extra}", "warning")

        self.endings = []
        for nid, node in self.nodes.items():
            if node["kind"] not in ("return", "end"):
                continue
            label = node["parent"]
            if node["kind"] == "return":
                in_main, in_called = label in main, label in called
                if (in_called or label in engine) and not in_main:
                    is_end = False
                elif not in_main and label not in self.reachable:
                    is_end = False  # código muerto: nadie llega acá (ya figura en "labels que no se alcanzan")
                elif in_main and not in_called:
                    is_end = True
                else:
                    is_end = label not in self.call_targets
                node["kind"] = "end" if is_end else "return"
                node["label"] = "Fin" if is_end else "return"
            if node["kind"] == "end":
                li = self.labels.get(label)
                reasons = self.returns.get(label, set())
                reason = "reinicio / menú principal" if nid.startswith("end:") else (
                    "fin de archivo" if "eof" in reasons and "return" not in reasons else "return")
                self.endings.append({
                    "label": label, "node": nid, "reason": self._end_reason(nid, reason),
                    "reachable": label in self.reachable or not self.has_start,
                    "file": li.file if li else None, "line": li.stmt.line if li else None,
                })
        self.expand_ending_hubs()
        self.ending_labels = {e["label"] for e in self.endings}

        unreachable = [n for n in self.labels if self.has_start and n not in self.reachable]
        if unreachable:
            self.warn(f"{len(unreachable)} labels no se alcanzan desde 'start': "
                      + ", ".join(unreachable[:8]) + ("…" if len(unreachable) > 8 else ""), "info")

    def _end_reason(self, nid: str, reason: str) -> str:
        """RPG Maker: Game Over o volver al título, según el comando que terminó el juego. GameMaker: game_end o
        game_restart."""
        if self.gm is not None and nid.startswith("end:") and reason == "reinicio / menú principal":
            li = self.labels.get(nid[4:])
            codes = []

            def scan_gm(stmts):
                for st in stmts:
                    if isinstance(st, m.Python) and pyexpr.ends_game(st.code):
                        codes.append(st.code)
                    for child in _children(st):
                        scan_gm(child)
            if li:
                scan_gm(li.stmt.block)
            kinds = {"reinicia el juego" if "game_restart" in c else "fin del juego" for c in codes}
            return " / ".join(sorted(kinds)) or reason
        if self.rm is None or not nid.startswith("end:"):
            return reason
        li = self.labels.get(nid[4:])
        codes = []

        def scan(stmts):
            for st in stmts:
                if isinstance(st, m.Python) and rmdata.ENDS_GAME in st.code:
                    codes.append(st.code)
                for child in _children(st):
                    scan(child)
        if li:
            scan(li.stmt.block)
        kinds = {"Game Over" if "Game Over" in c else "volver al título" for c in codes}
        return " / ".join(sorted(kinds)) or reason

    def _label_of(self, nid: str) -> str | None:
        node = self.nodes.get(nid)
        if node is None:
            return None
        return nid if node["kind"] == "label" else node.get("parent")

    def expand_ending_hubs(self) -> None:
        """Pantallas de "¿jugar otra vez?" compartidas por varios finales.

        Muchos juegos terminan cada final con `jump gameover` / `jump tryagain`: esa label
        es corta, recibe saltos desde muchos lugares y es la que termina el juego. El final
        de verdad es la label que salta ahí; la compartida queda como "pantalla final".
        """
        self.ending_hubs: dict[str, list[str]] = {}
        new: list[dict] = []
        for e in self.endings:
            hub = e["label"]
            preds = []
            for edge in self.edges.values():
                if edge["target"] != hub or edge["type"] not in ("jump", "fallthrough", "screen"):
                    continue
                src = self._label_of(edge["source"])
                if src and src != hub and src in self.labels and src not in preds:
                    preds.append(src)
            # un "router" (muchos saltos de salida, p. ej. el bucle principal de un point-and-click)
            # no es una pantalla final aunque mucha gente salte a él
            outs = {edge["target"] for edge in self.edges.values()
                    if edge["type"] in ("jump", "screen") and self._label_of(edge["source"]) == hub}
            router = len(outs) >= 3 and e["reason"] in ("return", "fin de archivo")
            if len(preds) < 3 or self.label_stats[hub]["words"] > 120 or router:
                new.append(e)
                continue
            self.ending_hubs[hub] = preds
            for p in preds:
                li = self.labels[p]
                new.append({"label": p, "node": p, "reason": f"termina en {hub}", "via": hub,
                            "reachable": p in self.reachable or not self.has_start,
                            "file": li.file, "line": li.stmt.line})
        seen, self.endings = set(), []
        for e in new:  # un final por label
            if e["label"] not in seen:
                seen.add(e["label"])
                self.endings.append(e)

    # ------------------------------------------- 6. rutas, idiomas, assets
    def simulate(self) -> None:
        self.routes = None
        if not self.has_start:
            return
        init = [(n, d.expr) for n, d in self.defines.items() if pyexpr.is_tracked(n)]
        for d in self.defaults:
            init.append((d.name[6:] if d.name.startswith("store.") else d.name, d.expr))
        screen_refs = {n: self.screen_refs_of(s.source)["jump"] for n, s in self.screens.items()}
        screen_returns = {n: list(dict.fromkeys(_SCREEN_RETURN.findall(s.source))) for n, s in self.screens.items()}
        try:
            sim = Simulator([(f["path"], f["stmts"]) for f in self.files], init, screen_refs, list(self.vars),
                            screen_returns)
            sim.screens_no_return = {n for n in self.screens if self.screen_never_returns(n)}
            sim.hubs = set(self.ending_hubs)
            self.routes = sim.run("start")
        except Exception as exc:  # el simulador nunca debe tirar abajo el análisis
            self.warn(f"No se pudo simular las rutas: {exc}", "warning")
            return
        if self.routes["complete"] and not self.routes["endings"] and self.endings:
            # terminó "completa" sin llegar a ningún final que el análisis estático sí encontró:
            # el juego avanza con pantallas/acciones propias (point-and-click) que no se pueden seguir
            self.routes["complete"] = False
            self.routes["reason"] = "el juego avanza con pantallas propias que no se pueden seguir"
        if not self.routes["complete"]:
            self.warn(f"La simulación de rutas quedó incompleta ({self.routes['reason']}): "
                      "los resultados de la pestaña Rutas son parciales.", "warning")
        reached = {e["label"] for e in self.routes["endings"]}
        # Finales que encontró la simulación y el análisis estático no (sigue más caminos:
        # pantallas, saltos calculados...): se suman a la lista.
        known = {e["label"] for e in self.endings}
        for se in self.routes["endings"]:
            label = se["label"]
            li = self.labels.get(label)
            if label in known or li is None:
                continue
            reason = se["examples"][0]["reason"] if se["examples"] else "return"
            nid = f"ret:{label}"
            if nid in self.nodes:
                self.nodes[nid].update(kind="end", label="Fin")
            self.endings.append({"label": label, "node": nid, "reason": reason, "reachable": True,
                                 "file": li.file, "line": li.stmt.line})
        for e in self.endings:
            if e["label"] not in reached and self.routes["complete"]:
                self.warn(f"El final '{e['label']}' no se alcanza en la simulación: "
                          "ninguna combinación de decisiones cumple las condiciones.", "info",
                          e["file"], e["line"])

    def translations(self) -> list[dict]:
        langs: dict[str, dict] = {}
        tl_rpy = {f[:-4] for f in self.tl_files if self.kinds[f] == "rpy"}
        for f in self.tl_files:
            parts = f.split("/")
            if len(parts) < 3 or parts[1] == "None":
                continue
            kind = self.kinds[f]
            if kind not in ("rpy", "rpyc") or (kind == "rpyc" and f[:-5] in tl_rpy):
                continue
            info = langs.setdefault(parts[1], {"lang": parts[1], "files": 0, "dialogue": 0, "strings": 0})
            try:
                if kind == "rpy":
                    text, _ = self.src.read_text(f)
                    d, s = count_tl_text(text)
                else:
                    d, s = count_translations(self.src.read_bytes(f))
            except Exception as exc:
                self.warn(f"No se pudo leer la traducción: {exc}", "info", f)
                continue
            info["files"] += 1
            info["dialogue"] += d
            info["strings"] += s
        total = sum(1 for x in self.dialogue if x["kind"] != "choice")
        out = []
        for info in sorted(langs.values(), key=lambda x: x["lang"]):
            info["coverage"] = round(min(1.0, info["dialogue"] / total), 3) if total else 0
            out.append(info)
        return out

    def sprite_data(self, all_files: list[str]) -> dict:
        """Imágenes armadas por el juego (LiveComposite, ConditionSwitch, layeredimage)."""
        if self.rm is not None or self.gm is not None:
            images = [f for f in all_files if self.kinds[f] == "image"] if self.rm is not None else []
            out = spr.build([], images)
            screen = self.rm["meta"]["screen"] if self.rm else (self.gm or {}).get("window") or [1280, 720]
            out.update(defs={}, transforms={}, pos_alias={}, screen=screen)
            return out
        defs: list[dict] = []
        for d in self.image_defs:
            if not d.expr:
                continue
            node = spr.parse_image_expr(d.expr)
            # también `Transform("x.png", …)` sin zoom: queda como archivo, pero el nombre no está en el mapa de imágenes
            if node and (node["k"] in ("comp", "switch", "xform", "color", "text") or (node["k"] == "file" and "(" in d.expr)):
                defs.append({"name": d.name, "file": d.file, "line": d.line, "node": node})
        transforms: dict[str, dict[str, str]] = {}
        aliases: dict[str, str] = {}
        screen = None
        for f in self.files:
            if f["compiled"]:
                continue
            try:
                text, _ = self.src.read_text(f["path"])
            except Exception:  # noqa: BLE001
                continue
            if "transform " in text:
                for k, v in spr.parse_transforms(text).items():
                    transforms.setdefault(k, v)
            # funciones tipo get_pos("left") -> leftpos
            for m in _POS_ALIAS.finditer(text):
                aliases.setdefault(m.group(1), m.group(2))
            gi = re.search(r"gui\.init\(\s*(\d+)\s*,\s*(\d+)", text)
            if gi and screen is None:
                screen = [int(gi.group(1)), int(gi.group(2))]
            sw = re.search(r"config\.screen_width\s*=\s*(\d+)", text)
            sh = re.search(r"config\.screen_height\s*=\s*(\d+)", text)
            if sw and sh and screen is None:
                screen = [int(sw.group(1)), int(sh.group(1))]
            if "image " in text:
                known = {d["name"] for d in defs}
                for name, node in spr.parse_atl_images(text).items():
                    if name not in known:
                        defs.append({"name": name, "file": f["path"], "line": 0, "node": node})
            if "layeredimage" not in text:
                continue
            for li in spr.parse_layeredimages(text):
                defs.append({"name": li["name"], "file": f["path"], "line": li["line"],
                             "node": {"k": "layered", "groups": li["groups"], "always": li["always"]}})
        images = [f for f in all_files if self.kinds[f] == "image"]
        out = spr.build(defs, images)
        out["defs"] = {d["name"]: {"file": d["file"], "line": d["line"], "node": d["node"]} for d in defs}
        out["transforms"] = transforms
        out["pos_alias"] = {k: v for k, v in aliases.items() if v in transforms}
        out["screen"] = screen or [1280, 720]
        return out

    def asset_maps(self, all_files: list[str]) -> tuple[dict, dict]:
        """Nombre de imagen/audio del juego → archivo, para las vistas previas."""
        if self.rm is not None:
            return self.rm_asset_maps(all_files)
        files = set(all_files)
        lower = {f.lower(): f for f in all_files}
        image_map: dict[str, str] = {}
        suffix: dict[str, str] = {}  # "bg/x.png" → archivo, por cada final de ruta (solo si no es ambiguo)
        dup: set[str] = set()
        for f in all_files:
            if self.kinds[f] != "image":
                continue
            parts = f.lower().split("/")
            for i in range(1, len(parts)):
                k = "/".join(parts[i:])
                if k in suffix and suffix[k] != f:
                    dup.add(k)
                suffix.setdefault(k, f)
        for k in dup:
            suffix.pop(k, None)
        for f in all_files:
            if self.kinds[f] == "image" and f.startswith("images/"):
                stem = f.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
                image_map.setdefault(stem, f)
        # nombres automáticos al estilo `config.automatic_images` (también los usan juegos que registran sus
        # imágenes con un bucle): "sprites/misha/misha_hips_grin.png" → "misha hips_grin", "misha hips grin"
        for f in all_files:
            if self.kinds[f] != "image" or f.startswith(("gui/", "tl/")):
                continue
            stem = f.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
            words = stem.replace("_", " ").split()
            for key in (stem, " ".join(words), " ".join(stem.split("_", 1)) if "_" in stem else None):
                if key:
                    image_map.setdefault(key, f)
        for d in self.image_defs:
            lit = pyexpr.literal_string(d.expr) if d.expr else None
            if lit:
                lit = lit.replace("\\", "/")
                # "/Alice/x.webp", "../images/x.png", "./x.png": Ren'Py los resuelve contra game/ (y busca también en images/)
                while lit.startswith(("../", "./", "/")):
                    lit = lit[3:] if lit.startswith("../") else lit[2:] if lit.startswith("./") else lit[1:]
                for cand in (lit, "images/" + lit):
                    real = lower.get(cand.lower())  # Windows no distingue mayúsculas: el juego tampoco
                    if real:
                        image_map[d.name] = real
                        break
                else:
                    real = suffix.get(lit.lower())  # ruta relativa a otra carpeta: se busca por el final de la ruta
                    if real:
                        image_map[d.name] = real
        audio_map: dict[str, str] = {}
        for f in all_files:
            if self.kinds[f] == "audio":
                audio_map.setdefault(f, f)
                if f.startswith("audio/"):
                    stem = f.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                    audio_map.setdefault("audio." + re.sub(r"\W", "_", stem.lower()), f)
        for name, d in self.defines.items():
            if name.startswith("audio."):
                lit = pyexpr.literal_string(d.expr)
                if lit and lit.lower() in lower:
                    audio_map[name] = lower[lit.lower()]
        return image_map, audio_map

    def rm_asset_maps(self, all_files: list[str]) -> tuple[dict, dict]:
        """RPG Maker: "Pueblo" → img/pictures/Pueblo.png, "parallax X" → img/parallaxes/X.png,
        "bgm/Pueblo" → audio/bgm/Pueblo.ogg (el juego guarda los nombres sin extensión)."""
        image_map: dict[str, str] = {}
        audio_map: dict[str, str] = {}
        # MV/MZ usa img/…; XP, VX y VX Ace usan Graphics/… (Panoramas = fondos de XP)
        prefixes = {"img/pictures/": "", "img/parallaxes/": "parallax ", "img/faces/": "face ",
                    "img/titles1/": "title ", "img/battlebacks1/": "battleback ",
                    "graphics/pictures/": "", "graphics/panoramas/": "parallax ", "graphics/parallaxes/": "parallax ",
                    "graphics/faces/": "face ", "graphics/titles/": "title ", "graphics/battlebacks/": "battleback "}
        for f in all_files:
            kind = self.kinds[f]
            stem = f.rsplit(".", 1)[0]
            low = f.lower()
            if kind == "image":
                for pre, key in prefixes.items():
                    if low.startswith(pre):
                        image_map.setdefault(key + stem[len(pre):], f)
                        image_map.setdefault((key + stem[len(pre):]).lower(), f)  # Windows no distingue mayúsculas
            elif kind == "audio" and low.startswith("audio/") and "/" in f[6:]:
                folder, name = stem[6:].split("/", 1)
                audio_map.setdefault(f"{folder.lower()}/{name}", f)
                audio_map.setdefault(f, f)
        return image_map, audio_map

    # ----------------------------------------------------------- 7. salida
    def run(self) -> dict:
        self.parse_all()
        self.collect()
        self.build_flow()
        self.collect_content()
        self.finalize_variables()
        self.endings_and_reach()
        self.simulate()
        return self.to_ir()

    def to_ir(self) -> dict:
        after_menu: dict[str, list[dict]] = defaultdict(list)
        for e in self.edges.values():
            if e["choice_id"]:
                mid, idx = e["choice_id"].rsplit("#", 1)
                menu = self.menus.get(mid)
                if menu:
                    menu["choices"][int(idx)]["targets"].append(
                        {"target": e["target"], "type": e["type"], "conds": e["conds"]})
            elif e["source"] in self.menus:
                after_menu[e["source"]].append(e)
        for cid in self.choice_continues:
            mid, idx = cid.rsplit("#", 1)
            menu = self.menus.get(mid)
            if menu:
                menu["choices"][int(idx)]["targets"] += [
                    {"target": e["target"], "type": "continue", "conds": e["conds"]} for e in after_menu[mid]]
        sim_choices = self.routes["choices"] if self.routes else {}
        for menu in self.menus.values():
            for c in menu["choices"]:
                s = sim_choices.get(c["id"])
                c["leads_to"] = s["endings"] if s else None
                c["offered"] = s["offered"] if s else None
                c["menu_reached"] = s["menu_reached"] if s else None
        sim_counts = {e["label"]: e["count"] for e in (self.routes or {}).get("endings", [])}
        for e in self.endings:
            e["sim_routes"] = sim_counts.get(e["label"], 0) if self.routes else None

        labels_out = []
        for name, li in self.labels.items():
            ls = self.label_stats[name]
            flags = {
                "start": name == "start",
                "ending": name in self.ending_labels,
                "subroutine": name in self.call_targets,
                "unreachable": self.has_start and name not in self.reachable,
                "has_menu": ls["menus"] > 0,
            }
            node = self.nodes[name]
            node.update(flags=flags, words=ls["words"], lines=ls["lines"])
            labels_out.append({
                "name": name, "title": li.stmt.title, "kind": li.stmt.kind,
                "file": li.file, "line": li.stmt.line, "params": li.stmt.params,
                "flags": flags, "lines": ls["lines"], "words": ls["words"], "menus": ls["menus"],
                "speakers": [c for c, _ in ls["speakers"].most_common()],
                "body": self.bodies.get(name, []),
            })

        for n in self.nodes.values():
            if n.get("parent") and "file" not in n:
                n["file"] = self.labels[n["parent"]].file if n["parent"] in self.labels else None

        chars_out = []
        palette_i = 0
        for ch in sorted(self.characters.values(), key=lambda c: (-c["lines"], c["name"] or "")):
            color = ch["color"]
            if not color:
                color = "#9aa3b2" if ch["id"] == "narrator" else PALETTE[palette_i % len(PALETTE)]
                palette_i += 1
            chars_out.append({
                **{k: v for k, v in ch.items() if k not in ("labels", "color")},
                "color": color,
                "labels": [{"label": k, "count": v} for k, v in ch["labels"].most_common()],
            })

        file_stats: dict[str, dict] = {f["path"]: {"labels": 0, "lines_dialogue": 0, "words": 0} for f in self.files}
        for li in self.labels.values():
            if li.file in file_stats:
                file_stats[li.file]["labels"] += 1
        for d in self.dialogue:
            if d["file"] in file_stats:
                file_stats[d["file"]]["words"] += word_count(d["text"])
                if d["kind"] != "choice":
                    file_stats[d["file"]]["lines_dialogue"] += 1
        files_out = [{"path": f["path"], "title": f.get("title"), "lines": f["lines"], "size": f["size"],
                      "compiled": f["compiled"], "archive": f["archive"], **file_stats[f["path"]]}
                     for f in self.files]

        all_files = [f for f in self.src.files() if not f.startswith("tl/")]
        kinds = self.kinds
        image_map, audio_map = self.asset_maps(all_files)
        assets = {
            "images_used": sorted(
                ({"tag": u["tag"], "count": u["count"], "scene": u["scene"],
                  "variants": [{"name": k, "count": v} for k, v in u["variants"].most_common()],
                  "labels": [k for k, _ in u["labels"].most_common(20)]} for u in self.image_uses.values()),
                key=lambda x: -x["count"]),
            "audio_used": sorted(
                ({"file": u["file"], "channel": u["channel"], "count": u["count"],
                  "labels": [k for k, _ in u["labels"].most_common(20)]} for u in self.audio_uses.values()),
                key=lambda x: -x["count"]),
            "images_declared": [{"name": i.name, "file": i.file, "line": i.line} for i in self.image_defs],
            "image_map": image_map,
            "audio_map": audio_map,
            "sprites": self.sprite_data(all_files),
            "files": {k: [f for f in all_files if kinds[f] == k] for k in ("image", "audio", "video", "font")},
        }

        story_menus = [mn for mn in self.menus.values() if mn.get("kind") != "map"]
        n_choices = sum(len(mn["choices"]) for mn in story_menus)
        speaking = [c for c in chars_out if c["lines"] > 0 and c["id"] != "narrator"]
        stats = {
            "words": self.total_words,
            "dialogue_lines": sum(1 for d in self.dialogue if d["kind"] != "choice"),
            "reading_minutes": round(self.total_words / READING_WPM),
            "labels": len(self.labels),
            "menus": len(story_menus),
            "maps": sum(1 for li in self.labels.values() if li.stmt.kind == "map"),
            "events": sum(1 for li in self.labels.values() if li.stmt.kind == "page"),
            "common_events": sum(1 for li in self.labels.values() if li.stmt.kind == "common"),
            "choices": n_choices,
            "characters": len(speaking),
            "endings": len(self.endings),
            "variables": len(self.vars),
            "files_rpy": len(self.files) - len(self.compiled),
            "files_compiled": len(self.compiled),
            "files_failed": len(self.compiled_failed),
            "archives": len(self.archives),
            "images_used": len(self.image_uses),
            "audio_used": len(self.audio_uses),
        }

        renpy_version = None
        if "script_version.txt" in all_files:
            try:
                renpy_version = self.src.read_bytes("script_version.txt").decode("utf-8", "replace").strip()
            except Exception:
                pass

        game = {
            "engine": self.src.engine,
            "engine_version": (self.rm["meta"]["version"] if self.rm
                               else self.gm["version"] if self.gm
                               else f"{self.cf['runtime']} (build {self.cf['build']})" if self.cf else renpy_version),
            "name": self.meta.get("config.name") or self.meta.get("config.window_title") or self.src.name,
            "version": self.meta.get("config.version"),
            "build_name": self.meta.get("build.name"),
            "renpy_version": renpy_version,
            "origin": self.src.origin,
            "analyzed_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "analyzer_version": __version__,
            "entry": "start" if self.has_start else None,
        }

        variables = sorted(self.vars.values(), key=lambda v: (-(len(v["writes"]) + len(v["reads"])), v["name"]))

        return {
            "schema": 1,
            "game": game,
            "inventory": self.rm.get("inventory") if self.rm else None,
            "stats": stats,
            "files": files_out,
            "characters": chars_out,
            "labels": labels_out,
            "menus": list(self.menus.values()),
            "variables": variables,
            "endings": self.endings,
            "graph": {"nodes": list(self.nodes.values()), "edges": list(self.edges.values())},
            "dialogue": self.dialogue,
            "assets": assets,
            "screens": [{"name": s.name, "file": s.file, "line": s.line} for s in self.screens.values()],
            "archives": self.archives,
            "routes": self.routes,
            "translations": self.translations(),
            "warnings": _group_warnings(self.warnings),
            **({"gamemaker": self.gm} if self.gm else {}),
            **({"clickteam": self.cf} if self.cf else {}),
        }


def _group_warnings(warnings: list[dict]) -> list[dict]:
    """El mismo aviso repetido en muchos lugares se muestra una sola vez, con la cuenta."""
    groups: dict[tuple, list[dict]] = {}
    for w in warnings:
        groups.setdefault((w["level"], w["message"]), []).append(w)
    out = []
    for (level, message), ws in groups.items():
        if len(ws) <= 3:
            out += ws
            continue
        first = ws[0]
        places = ", ".join(f"{w['file']}:{w['line']}" for w in ws[1:6] if w["file"])
        more = f" y {len(ws) - 6} más" if len(ws) > 6 else ""
        out.append({**first, "message": f"{message} — en {len(ws)} lugares (también {places}{more})"})
    return out


def analyze_source(src: GameSource) -> dict:
    return Analyzer(src).run()


def analyze_path(path, display_name: str | None = None) -> dict:
    src = open_game(path, display_name)
    try:
        ir = analyze_source(src)
    finally:
        src.close()
    # Ruta original, para poder mostrar imágenes y audio después (no para .zip subidos).
    ir["game"]["source_path"] = None if display_name else str(Path(path).expanduser().resolve())
    return ir
