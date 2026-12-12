"""GameMaker → modelo del visor: rooms, eventos de objeto y scripts como labels del mismo modelo que Ren'Py y
RPG Maker (`model.py`), para que el analizador saque de ahí el flujo, las variables, el guion y los personajes.

Cómo se traduce (nunca se ejecuta el código del juego):
- Cada room es un "mapa": al entrar llama al evento Create de sus instancias, al código de creación de las
  instancias y de la room y al evento Room Start; después, como en RPG Maker, el jugador "elige" qué evento ocurre
  (paso, colisión, alarma, tecla…) entre los de los objetos que hay en la room.
- Cada evento de objeto y cada función de script es una label. `room_goto(rm_x)` es un salto a la room,
  `instance_create*(…, obj)` llama al Create del objeto, `event_user(n)` y `event_inherited()` al evento que
  corresponde, y una llamada a una función del juego llama a su label.
- Las asignaciones a `global.*` y a variables de objetos son código que el analizador sigue (variables y rutas).
- El sistema de diálogo se detecta (§6 del plan): la función del juego (o el arreglo) que más textos recibe.
  Esos textos son las líneas del guion.

Las condiciones y asignaciones se escriben en la sintaxis de expresiones de Python que entiende el analizador
(`and`, `not`, `True`), con los nombres de GameMaker (`global.oro`, `obj_jugador.velocidad`).
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import gml
from . import model as m

GAME_END = "game_end()"  # lo reconoce `pyexpr.ends_game`

# variables propias de cada instancia que maneja el motor: no son "estado del juego" para el análisis
BUILTIN_VARS = {
    "x", "y", "xprevious", "yprevious", "xstart", "ystart", "hspeed", "vspeed", "speed", "direction", "friction",
    "gravity", "gravity_direction", "path_index", "path_position", "path_speed", "path_orientation", "path_scale",
    "path_endaction", "path_positionprevious", "sprite_index", "image_index", "image_speed", "image_xscale",
    "image_yscale", "image_angle", "image_alpha", "image_blend", "image_number", "mask_index", "depth", "layer",
    "visible", "solid", "persistent", "alarm", "object_index", "id", "bbox_left", "bbox_right", "bbox_top",
    "bbox_bottom", "sprite_width", "sprite_height", "sprite_xoffset", "sprite_yoffset", "timeline_index",
    "timeline_position", "timeline_speed", "timeline_running", "timeline_loop", "in_sequence", "in_collision_tree",
    "room", "room_width", "room_height", "room_speed", "room_persistent", "view_xview", "view_yview", "view_wview",
    "view_hview", "view_camera", "view_visible", "view_enabled", "keyboard_key", "keyboard_lastkey",
    "keyboard_lastchar", "keyboard_string", "mouse_x", "mouse_y", "mouse_button", "current_time", "delta_time",
    "fps", "fps_real", "instance_count", "argument", "argument_count", "self", "other", "all", "noone",
    "background_color", "background_colour", "health", "lives", "score", "event_type", "event_number",
    "event_object", "async_load", "application_surface", "browser_width", "browser_height", "display_aa",
    "os_type", "os_device", "working_directory", "program_directory", "temp_directory", "game_id",
    "game_display_name", "game_project_name", "debug_mode", "pi",
}
CONSTANTS = {"noone": "-4", "all": "-3", "true": "True", "false": "False", "undefined": "None", "pi": "3.141592653589793"}
INSTANCE_CREATE = {"instance_create": 2, "instance_create_layer": 3, "instance_create_depth": 3}
ROOM_GOTO = {"room_goto", "room_goto_next", "room_goto_previous", "room_restart"}
GAME_ENDS = {"game_end", "game_restart"}
PY_BINOPS = {"div": "//", "mod": "%", "&&": "and", "||": "or"}
_HUMAN = re.compile(r"[^\W\d_]{2,}")
# arreglos paralelos al del texto que dicen quién habla: un retrato (sprite) o el objeto que habla, con el mismo índice
SPRITE_HINTS = ("prt", "portrait", "face", "port", "avatar", "head")
OBJECT_HINTS = ("talker", "speaker", "who", "char", "actor")
_NAME_NOISE = {"spr", "obj", "portrait", "face", "head", "npc", "actor", "talk", "sprite", "port", "dialogue", "dlg",
               "overworld", "ow", "big", "small", "the"}
_NOT_NAMES = {"none", "blank", "empty", "null", "default", "noone", "self", "other", "player", "textbox", "text"}
_SPEAKER_PREFIX = re.compile(r"^\s*([A-ZÁÉÍÓÚÑ][\w'.-]*(?: [A-ZÁÉÍÓÚÑ][\w'.-]*){0,2})\s*:\s+(\S.*)$", re.S)

EVENT_NAMES = {
    "Create": "Crear", "Destroy": "Destruir", "CleanUp": "Limpiar", "Step_0": "Paso", "Step_1": "Paso (inicio)",
    "Step_2": "Paso (fin)", "Draw_0": "Dibujar", "Draw_64": "Dibujar GUI", "Draw_72": "Antes de dibujar",
    "Draw_73": "Después de dibujar", "Draw_74": "Antes de GUI", "Draw_75": "Después de GUI", "Draw_76": "Pre-dibujado",
    "Draw_77": "Post-dibujado", "Other_0": "Fuera de la room", "Other_1": "Borde de la room",
    "Other_2": "Inicio del juego", "Other_3": "Fin del juego", "Other_4": "Inicio de la room",
    "Other_5": "Fin de la room", "Other_7": "Fin de la animación", "Other_8": "Fin del camino",
}


def event_trigger(event: str) -> str:
    """Cómo se dispara un evento: "collision" (contacto), "input" (tecla/ratón), "timer" (alarma), "auto" (Step/Draw:
    corre solo, el jugador no lo elige) u "other"."""
    kind = event.partition("_")[0]
    if kind == "Collision":
        return "collision"
    if kind in ("Keyboard", "KeyPress", "KeyRelease", "Mouse"):
        return "input"
    if kind == "Alarm":
        return "timer"
    if kind in ("Step", "Draw"):
        return "auto"
    return "other"


def event_title(event: str) -> str:
    """`Collision_obj_jugador` → "Colisión con obj_jugador", `Alarm_0` → "Alarma 0"…"""
    if event in EVENT_NAMES:
        return EVENT_NAMES[event]
    kind, _, rest = event.partition("_")
    if kind in EVENT_NAMES and rest == "0":
        return EVENT_NAMES[kind]
    if kind == "Collision":
        return f"Colisión con {rest}"
    if kind == "Alarm":
        return f"Alarma {rest}"
    if kind == "Other" and rest.isdigit() and 10 <= int(rest) <= 25:
        return f"Evento de usuario {int(rest) - 10}"
    if kind == "Other" and rest.isdigit() and 60 <= int(rest) <= 75:
        return f"Asíncrono {rest}"
    if kind in ("Keyboard", "KeyPress", "KeyRelease"):
        what = {"Keyboard": "Tecla", "KeyPress": "Tecla pulsada", "KeyRelease": "Tecla soltada"}[kind]
        return f"{what} {_key_name(rest)}"
    if kind in ("Mouse", "Gesture"):
        return f"{'Ratón' if kind == 'Mouse' else 'Gesto'} {rest}"
    return event


def _key_name(code: str) -> str:
    if not code.isdigit():
        return code
    n = int(code)
    names = {37: "←", 38: "↑", 39: "→", 40: "↓", 13: "Enter", 32: "Espacio", 27: "Esc", 16: "Shift", 17: "Ctrl",
             8: "Retroceso", 9: "Tab", 0: "(ninguna)", 1: "(cualquiera)"}
    if n in names:
        return names[n]
    if 48 <= n <= 90:
        return chr(n)
    return code


def is_human(text: object) -> bool:
    """Texto para leer (no un nombre de archivo, una clave o un formato): tiene palabras y algún espacio."""
    if not isinstance(text, str) or len(text) < 4:
        return False
    return (" " in text.strip() or len(text) > 16) and bool(_HUMAN.search(text)) and "\\\\" not in text \
        and not re.fullmatch(r"[\w./\\:-]+", text)


# ====================================================================== contexto
@dataclass
class Ctx:
    """Dónde se está traduciendo: la entrada de código (archivo y líneas), el objeto que es `self`…"""
    file: str
    label: str
    self_obj: str | None = None  # objeto dueño del evento (None en scripts)
    other: str | None = None  # el `other` conocido (en colisiones y adentro de `with`)
    room: str | None = None  # la room, si se sabe (código de creación)
    locals: set = field(default_factory=set)
    params: dict = field(default_factory=dict)
    event: str | None = None
    speakers: dict = field(default_factory=dict)  # índice del arreglo de diálogo → quién habla


class Converter:
    def __init__(self, gm):
        self.gm = gm
        self.sm = gm.summary()
        self.warnings: list[dict] = []
        self.files: list[dict] = []
        self.objects = {o["name"]: o for o in self.sm["objects"]}
        self.rooms = [r["name"] for r in self.sm["rooms"]]
        self.room_order = self.sm.get("room_order") or self.rooms
        self.room_set = set(self.rooms)
        self.assets: set[str] = set(self.objects) | self.room_set
        for key in ("sprites", "sounds", "backgrounds", "fonts", "paths", "timelines", "shaders"):
            for a in self.sm.get(key) or []:
                if isinstance(a, dict) and a.get("name"):
                    self.assets.add(a["name"])
        self.sprite_names = [s["name"] for s in self.sm.get("sprites") or []]
        self.object_names = [o["name"] for o in self.sm["objects"]]
        self.trees: dict[str, gml.Block] = {}  # entrada de código → árbol (con las líneas del texto que se muestra)
        self.functions: dict[str, tuple[str, gml.Function]] = {}  # nombre → (entrada, definición)
        self.globalvars: set[str] = set()
        self.created: set[str] = set()  # objetos que se crean con instance_create*
        self.obj_rooms: dict[str, list[str]] = defaultdict(list)
        self.dialog: dict = {"chosen": [], "candidates": []}
        self.events: dict[str, dict[str, str]] = {}  # objeto → evento → entrada de código (con herencia)
        self.code_names: list[str] = []
        self.entry_info: dict[str, dict] = {}
        self.room_data: dict[str, dict | None] = {}
        self.meaningful: dict[str, bool] = {}
        self.dialog_funcs: dict[str, dict] = {}
        self.dialog_arrays: set[str] = set()
        self.own_events: dict[str, dict[str, str]] = {}
        self.stats = Counter()

    def warn(self, message: str, level: str = "info", file: str | None = None, line: int | None = None) -> None:
        self.warnings.append({"level": level, "message": message, "file": file, "line": line})

    # ------------------------------------------------------------------ lectura
    def load(self) -> None:
        entries = self.gm.code_list()
        self.code_names = [e["name"] for e in entries]
        self.entry_info = {e["name"]: e for e in entries}
        own: dict[str, dict[str, str]] = defaultdict(dict)
        failed = 0
        for e in entries:
            try:
                tree = self.gm.code_tree(e["name"])
            except Exception:  # noqa: BLE001 - un bloque roto no tumba el análisis
                tree = None
            if tree is None:
                failed += 1
                continue
            self.trees[e["name"]] = tree
            if e["kind"] == "object" and e.get("owner") and e.get("event"):
                own[e["owner"]][e["event"]] = e["name"]
        if failed:
            self.warn(f"{failed} bloques de código no se pudieron leer y no se analizan.", "warning")
        # eventos con herencia: los del padre que el hijo no redefine
        for name in self.objects:
            evs, seen, cur = {}, set(), name
            while cur and cur not in seen and cur in self.objects:
                seen.add(cur)
                for ev, code in own.get(cur, {}).items():
                    evs.setdefault(ev, code)
                cur = self.objects[cur].get("parent")
            self.events[name] = evs
        self.own_events = own

    def scan(self) -> None:
        """Primera pasada: funciones, `globalvar`, objetos creados, y candidatos a sistema de diálogo."""
        calls: dict[str, list[list]] = defaultdict(list)  # función → argumentos constantes de cada llamada
        arrays: Counter = Counter()
        for name, tree in self.trees.items():
            for node in gml.walk(tree):
                if isinstance(node, gml.Function) and node.name:
                    self.functions.setdefault(node.name, (name, node))
                elif isinstance(node, gml.VarDecl) and node.kind == "globalvar":
                    self.globalvars.update(n for n, _ in node.items)
                elif isinstance(node, gml.Call) and isinstance(node.func, gml.Name):
                    fn = node.func.name
                    if fn in INSTANCE_CREATE and len(node.args) > INSTANCE_CREATE[fn]:
                        obj = _asset_name(node.args[INSTANCE_CREATE[fn]])
                        if obj:
                            self.created.add(obj)
                    calls[fn].append([gml.const_value(a) for a in node.args])
                elif isinstance(node, gml.Assign) and node.op == "=" and is_human(gml.const_value(node.value)):
                    base = _array_base(node.target)
                    if base:
                        arrays[base] += 1
        # funciones de scripts viejos (sin `function`): el script entero es la función
        for name in self.trees:
            if name.startswith("gml_Script_") and name[11:] not in self.functions:
                self.functions[name[11:]] = (name, None)
        for rm_name in self.rooms:
            try:
                room = self.gm.room(rm_name)
            except Exception:  # noqa: BLE001
                room = None
            self.room_data[rm_name] = room
            for inst in (room or {}).get("instances") or []:
                obj = inst.get("object")
                if obj and rm_name not in self.obj_rooms[obj]:
                    self.obj_rooms[obj].append(rm_name)
        self.detect_dialog(calls, arrays)

    def detect_dialog(self, calls: dict[str, list[list]], arrays: Counter) -> None:
        cands = []
        for fn, arg_lists in calls.items():
            if fn not in self.functions:
                continue  # solo funciones del juego: las del motor (draw_text…) son interfaz, no diálogo
            if re.search(r"(^|_)(debug|log|trace|error|warn|print|assert|crash)(_|$)", fn, re.I):
                continue  # mensajes para el programador
            n = sum(1 for args in arg_lists if any(is_human(a) for a in args))
            if n:
                cands.append({"kind": "function", "name": fn, "count": n, **self._arg_roles(arg_lists)})
        for base, n in arrays.items():
            cands.append({"kind": "array", "name": base, "count": n})
        cands.sort(key=lambda c: -c["count"])
        self.dialog["candidates"] = cands[:10]
        top = cands[0]["count"] if cands else 0
        if top >= 3:
            self.dialog["chosen"] = [c for c in cands[:3] if c["count"] >= max(3, top // 4)]
        self.dialog_funcs = {c["name"]: c for c in self.dialog["chosen"] if c["kind"] == "function"}
        self.dialog_arrays = {c["name"] for c in self.dialog["chosen"] if c["kind"] == "array"}
        if self.dialog["chosen"]:
            names = ", ".join(("" if c["kind"] == "function" else "el arreglo ") + c["name"] +
                              ("()" if c["kind"] == "function" else "") + f" ({c['count']} textos)"
                              for c in self.dialog["chosen"])
            self.warn(f"Sistema de diálogo detectado: {names}. Los textos que recibe son las líneas del guion; los "
                      "demás textos del código no se cuentan como diálogo.", "info")
        elif self.trees:
            self.warn("No se detectó un sistema de diálogo (ninguna función del juego recibe textos): el guion y los "
                      "personajes quedan vacíos, salvo los show_message.", "info")

    @staticmethod
    def _arg_roles(arg_lists: list[list]) -> dict:
        """Qué argumento trae el texto y cuál, si alguno, el nombre de quien habla (un texto corto)."""
        text_hits, short_hits = Counter(), Counter()
        for args in arg_lists:
            human = [i for i, a in enumerate(args) if is_human(a)]
            if not human:
                continue
            ti = max(human, key=lambda i: len(args[i]))
            text_hits[ti] += 1
            for i, a in enumerate(args):
                if i != ti and isinstance(a, str) and len(a) <= 24 and len(a.split()) <= 3:
                    short_hits[i] += 1
        text = text_hits.most_common(1)[0][0] if text_hits else 0
        total = sum(text_hits.values())
        speaker = next((i for i, n in short_hits.most_common() if i != text and n * 2 >= total), None)
        return {"text_arg": text, "speaker_arg": speaker}

    # ------------------------------------------------------------------ nombres
    def label_of_event(self, obj: str, event: str) -> str | None:
        return self.events.get(obj, {}).get(event)

    def var_name(self, name: str, ctx: Ctx) -> str | None:
        """Nombre de una variable suelta para el análisis, o None si es local o del motor."""
        if name in ctx.params:
            return ctx.params[name]
        if name in ctx.locals or name in BUILTIN_VARS or name in self.assets:
            return None
        if name in self.globalvars:
            return f"global.{name}"
        if ctx.self_obj and self.objects.get(ctx.self_obj, {}).get("persistent"):
            return f"{ctx.self_obj}.{name}"
        return None

    def py(self, e: gml.Node | None, ctx: Ctx, prec: int = 0) -> str:
        """Expresión de GML → expresión de Python con los nombres de GameMaker."""
        if e is None:
            return "None"
        if isinstance(e, gml.Const):
            if e.kind == "string":
                return json.dumps(e.value, ensure_ascii=False)
            if e.kind == "bool":
                return "True" if e.value else "False"
            if e.kind == "undefined":
                return "None"
            if e.kind == "asset":
                return self.asset(str(e.value))
            v = e.value
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            return repr(v)
        if isinstance(e, gml.Name):
            if e.name in CONSTANTS:
                return CONSTANTS[e.name]
            if e.name == "self":
                return ctx.self_obj or "self"
            if e.name == "other":
                return ctx.other or "other"
            if e.name in ctx.params:
                return ctx.params[e.name]
            if e.name in self.assets and e.name not in ctx.locals:
                return self.asset(e.name)
            if e.name in ctx.locals or e.name in BUILTIN_VARS or e.name == "global":
                return e.name
            return self.var_name(e.name, ctx) or (f"{ctx.self_obj}.{e.name}" if ctx.self_obj else e.name)
        if isinstance(e, gml.Field):
            return f"{self._owner(e.obj, ctx)}.{e.name}"
        if isinstance(e, gml.Index):
            idx = ", ".join(self.py(i, ctx) for i in e.index)
            return f"{self.py(e.obj, ctx, 9)}[{idx}]"
        if isinstance(e, gml.Call):
            fn = e.func.name if isinstance(e.func, gml.Name) else self.py(e.func, ctx, 9)
            return f"{fn}({', '.join(self.py(a, ctx) for a in e.args)})"
        if isinstance(e, gml.New):
            fn = e.func.name if isinstance(e.func, gml.Name) else self.py(e.func, ctx, 9)
            return f"{fn}({', '.join(self.py(a, ctx) for a in e.args)})"
        if isinstance(e, gml.Unary):
            if e.op == "!":
                return _paren(f"not {self.py(e.expr, ctx, 3)}", 2, prec)
            if e.op in ("-", "+", "~"):
                return _paren(f"{e.op}{self.py(e.expr, ctx, 8)}", 8, prec)
            return self.py(e.expr, ctx, prec)  # ++/-- dentro de una expresión: se ve el valor
        if isinstance(e, gml.Binary):
            if e.op == "??":
                a = self.py(e.left, ctx, 4)
                return _paren(f"{a} if {a} is not None else {self.py(e.right, ctx, 1)}", 0, prec)
            if e.op == "^^":
                return _paren(f"bool({self.py(e.left, ctx)}) != bool({self.py(e.right, ctx)})", 4, prec)
            op = PY_BINOPS.get(e.op, e.op)
            p = {"or": 1, "and": 2, "==": 4, "!=": 4, "<": 4, "<=": 4, ">": 4, ">=": 4, "|": 5, "^": 5, "&": 5,
                 "<<": 6, ">>": 6, "+": 6, "-": 6, "*": 7, "/": 7, "//": 7, "%": 7}.get(op, 7)
            return _paren(f"{self.py(e.left, ctx, p)} {op} {self.py(e.right, ctx, p + 1)}", p, prec)
        if isinstance(e, gml.Ternary):
            return _paren(f"{self.py(e.then, ctx, 1)} if {self.py(e.cond, ctx, 1)} else {self.py(e.other, ctx, 0)}",
                          0, prec)
        if isinstance(e, gml.ArrayLit):
            return "[" + ", ".join(self.py(i, ctx) for i in e.items) + "]"
        if isinstance(e, gml.StructLit):
            return "{" + ", ".join(f"{json.dumps(k)}: {self.py(v, ctx)}" for k, v in e.items) + "}"
        if isinstance(e, gml.Template):
            parts = [json.dumps(p, ensure_ascii=False) if isinstance(p, str) else f"str({self.py(p, ctx)})"
                     for p in e.parts]
            return _paren(" + ".join(parts) or '""', 6, prec)
        if isinstance(e, gml.Function):
            return "function"
        return "None"

    def asset(self, name: str) -> str:
        """Las rooms se escriben como texto ("rm_bosque"): así el análisis puede comparar `room == "rm_bosque"` (cada
        room deja `room` con su nombre al entrar)."""
        return json.dumps(name) if name in self.room_set else name

    def _owner(self, obj: gml.Node, ctx: Ctx) -> str:
        if isinstance(obj, gml.Name):
            if obj.name == "global":
                return "global"
            if obj.name == "self":
                return ctx.self_obj or "self"
            if obj.name == "other":
                return ctx.other or "other"
            if obj.name in self.objects:
                return obj.name
        return self.py(obj, ctx, 9)

    def target(self, t: gml.Node, ctx: Ctx) -> str | None:
        """Nombre de Python de lo que se asigna, si es estado del juego (global u objeto); None si es local o del
        motor."""
        base = t.obj if isinstance(t, gml.Index) else t
        if isinstance(base, gml.Name):
            if base.name in ctx.params:
                return None
            if self.var_name(base.name, ctx) is None:
                return None
        elif isinstance(base, gml.Field):
            if base.name in BUILTIN_VARS:
                return None
            owner = self._owner(base.obj, ctx)
            if owner != "global" and not self.objects.get(owner, {}).get("persistent"):
                return None  # variable de una instancia que no persiste: no es estado del juego
        else:
            return None
        return self.py(t, ctx)

    # ------------------------------------------------------------------ sentencias
    def stmts(self, nodes: list[gml.Node] | gml.Node | None, ctx: Ctx) -> list[m.Stmt]:
        if nodes is None:
            return []
        if isinstance(nodes, gml.Block):
            nodes = nodes.body
        elif not isinstance(nodes, list):
            nodes = [nodes]
        saved = ctx.speakers
        if self.dialog_arrays:
            found = self.parallel_speakers(nodes)
            if found:
                ctx.speakers = {**saved, **found}
        out: list[m.Stmt] = []
        for n in nodes:
            out += self.stmt(n, ctx)
        ctx.speakers = saved
        return out

    def parallel_speakers(self, nodes: list[gml.Node]) -> dict:
        """`prt[1] = spr_portrait_ceroba_neutral` o `talker[1] = obj_ceroba_npc` en el mismo bloque que
        `message[1] = "…"`: la línea 1 la dice Ceroba."""
        out = {}
        for n in nodes:
            if not (isinstance(n, gml.Assign) and n.op == "=" and isinstance(n.target, gml.Index)
                    and len(n.target.index) == 1):
                continue
            idx = gml.const_value(n.target.index[0])
            base = (_array_base(n.target) or "").rsplit(".", 1)[-1].lower()
            if not isinstance(idx, (int, float)) or not base:
                continue
            kind = "sprite" if base.startswith(SPRITE_HINTS) else "object" if base.startswith(OBJECT_HINTS) else None
            if kind is None:
                continue
            who = self.speaker_from_asset(n.value, kind)
            if who:
                out[int(idx)] = who
        return out

    def speaker_from_asset(self, e: gml.Node, kind: str) -> str | None:
        name = _asset_name(e)
        if name is None:
            v = gml.const_value(e)
            names = self.sprite_names if kind == "sprite" else self.object_names
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < int(v) < len(names) and v == int(v):
                name = names[int(v)]  # bytecode viejo: el recurso queda como número
        if not name or (name not in self.assets):
            return None
        for token in name.lower().split("_"):
            if len(token) >= 3 and token.isalpha() and token not in _NAME_NOISE and token not in _NOT_NAMES:
                return token.capitalize()
        return None

    def other_stmt(self, n: gml.Node, ctx: Ctx) -> m.Other:
        text = gml.fmt_stmt(n)[0].strip() if not isinstance(n, gml.Unknown) else f"/* {n.text} */"
        return m.Other(file=ctx.file, line=n.line, keyword="gml", text=text)

    def stmt(self, n: gml.Node, ctx: Ctx) -> list[m.Stmt]:  # noqa: C901 - un caso por sentencia
        f, ln = ctx.file, n.line
        if isinstance(n, gml.VarDecl):
            out = []
            for name, value in n.items:
                if n.kind == "var":
                    ctx.locals.add(name)
                if value is not None:
                    out += self.calls_in(value, ctx)
            if n.kind == "globalvar" or any(v is not None for _, v in n.items):
                out.append(self.other_stmt(n, ctx))
            return out
        if isinstance(n, gml.Assign):
            out = self.calls_in(n.value, ctx)
            say = self.array_say(n, ctx)
            if say is not None:
                return out + [say]
            t = self.target(n.target, ctx)
            if t is None or n.op == "??=":
                return out + [self.other_stmt(n, ctx)]
            op = {"=": "="}.get(n.op, n.op)
            value = self.py(n.value, ctx)
            if isinstance(n.value, gml.Call) and isinstance(n.value.func, gml.Name) and \
                    n.value.func.name in self.functions:
                value = "None"  # lo que devuelve una función del juego no se calcula
            return out + [m.Python(file=f, line=ln, code=f"{t} {op} {value}")]
        if isinstance(n, gml.ExprStmt):
            e = n.expr
            if isinstance(e, gml.Unary) and e.op in ("++pre", "--pre", "++post", "--post"):
                t = self.target(e.expr, ctx)
                if t is None:
                    return [self.other_stmt(n, ctx)]
                return [m.Python(file=f, line=ln, code=f"{t} {'+=' if '++' in e.op else '-='} 1")]
            if isinstance(e, gml.Call):
                return self.call_stmt(e, n, ctx)
            return self.calls_in(e, ctx) + [self.other_stmt(n, ctx)]
        if isinstance(n, gml.If):
            menu = self.question(n, ctx)
            if menu is not None:
                return [menu]
            st = m.If(file=f, line=ln)
            cur: gml.Node | None = n
            while isinstance(cur, gml.If):
                st.entries.append(m.IfEntry(line=cur.line or ln, condition=self.py(cur.cond, ctx),
                                            block=self.stmts(cur.then, ctx)))
                other = cur.other
                if isinstance(other, gml.Block) and len(other.body) == 1 and isinstance(other.body[0], gml.If):
                    other = other.body[0]
                if not isinstance(other, gml.If):
                    if other is not None:
                        st.entries.append(m.IfEntry(line=getattr(other, "line", 0) or ln, condition=None,
                                                    block=self.stmts(other, ctx)))
                    break
                cur = other
            # las llamadas de la primera condición van antes (las de un `else if` no se pueden ubicar)
            return self.calls_in(n.cond, ctx) + [st]
        if isinstance(n, gml.Switch):
            return self.switch(n, ctx)
        if isinstance(n, gml.Loop):
            return self.loop(n, ctx)
        if isinstance(n, gml.Jump):
            if n.kind == "return":
                return self.calls_in(n.value, ctx) + [m.Return(file=f, line=ln, expr=self.py(n.value, ctx)
                                                               if n.value is not None else None)]
            if n.kind == "exit":
                return [m.Return(file=f, line=ln)]
            if n.kind in ("break", "continue"):
                return []
            return [self.other_stmt(n, ctx)]
        if isinstance(n, gml.Block):
            return self.stmts(n, ctx)
        if isinstance(n, gml.Try):
            return self.stmts(n.body, ctx) + self.stmts(n.final, ctx)
        if isinstance(n, gml.Function):
            if n.name:  # se analiza como label propia
                return []
            return [self.other_stmt(n, ctx)]
        if isinstance(n, (gml.Enum, gml.Macro)):
            return []
        return [self.other_stmt(n, ctx)]

    def question(self, n: gml.If, ctx: Ctx) -> m.Menu | None:
        """`if (show_question("¿…?")) {…} else {…}`: una decisión del jugador con las opciones Sí y No."""
        cond, yes, no = n.cond, n.then, n.other
        if isinstance(cond, gml.Unary) and cond.op == "!":
            cond, yes, no = cond.expr, no, yes
        if not (isinstance(cond, gml.Call) and isinstance(cond.func, gml.Name) and cond.func.name == "show_question"
                and cond.args and isinstance(gml.const_value(cond.args[0]), str)):
            return None
        ln = n.line
        menu = m.Menu(file=ctx.file, line=ln)
        menu.captions.append(self.say(gml.const_value(cond.args[0]), None, ctx, ln))
        for text, body in (("Sí", yes), ("No", no)):
            menu.choices.append(m.MenuChoice(line=ln, text=text, block=self.stmts(body, ctx)))
        return menu

    def switch(self, n: gml.Switch, ctx: Ctx) -> list[m.Stmt]:
        subject = self.py(n.expr, ctx, 4)
        st = m.If(file=ctx.file, line=n.line)
        pending: list[str] = []
        default_block = None
        for value, body in n.cases:
            if value is None:
                default_block = body
                if body:
                    continue
                continue
            pending.append(f"{subject} == {self.py(value, ctx, 5)}")
            if not body:
                continue  # sin cuerpo: se junta con el caso siguiente
            line = next((b.line for b in body if b.line), n.line)
            st.entries.append(m.IfEntry(line=line, condition=" or ".join(pending), block=self.stmts(body, ctx)))
            pending = []
        if default_block:
            line = next((b.line for b in default_block if b.line), n.line)
            st.entries.append(m.IfEntry(line=line, condition=None, block=self.stmts(default_block, ctx)))
        out = self.calls_in(n.expr, ctx)
        return out + ([st] if st.entries else [])

    def loop(self, n: gml.Loop, ctx: Ctx) -> list[m.Stmt]:
        f, ln = ctx.file, n.line
        if n.kind == "with":
            inner = Ctx(**{**ctx.__dict__, "locals": ctx.locals, "params": ctx.params})
            target = _asset_name(n.cond) if n.cond is not None else None
            if isinstance(n.cond, gml.Name) and n.cond.name == "other":
                target = ctx.other
            inner.other = ctx.self_obj
            inner.self_obj = target if target in self.objects else None
            body = self.stmts(n.body, inner)
            return self.calls_in(n.cond, ctx) + body
        if n.kind == "repeat":
            return self.calls_in(n.cond, ctx) + self.stmts(n.body, ctx)  # se analiza como si corriera una vez
        out = self.stmts(n.init, ctx) if n.init is not None else []
        body = self.stmts(n.body, ctx) + (self.stmts(n.step, ctx) if n.step is not None else [])
        if n.kind == "do":
            return out + body + [m.While(file=f, line=ln, condition=f"not ({self.py(n.cond, ctx)})", block=list(body))]
        return out + [m.While(file=f, line=ln, condition=self.py(n.cond, ctx) if n.cond is not None else "True",
                              block=body)]

    # ------------------------------------------------------------------ llamadas
    def calls_in(self, e: gml.Node | None, ctx: Ctx) -> list[m.Stmt]:
        """Las llamadas que cambian el flujo y van adentro de una expresión (`var i = instance_create(…)`)."""
        if e is None:
            return []
        out = []
        for node in gml.walk(e):
            if isinstance(node, gml.Function):
                break
            if isinstance(node, gml.Call) and isinstance(node.func, gml.Name):
                out += self.flow_call(node, ctx, statement=False)
        return out

    def call_stmt(self, e: gml.Call, n: gml.Node, ctx: Ctx) -> list[m.Stmt]:
        pre = []
        for a in e.args:
            pre += self.calls_in(a, ctx)
        if not isinstance(e.func, gml.Name):
            return pre + [self.other_stmt(n, ctx)]
        fn = e.func.name
        f, ln = ctx.file, n.line or e.line
        if fn in self.dialog_funcs:
            say = self.dialog_say(e, self.dialog_funcs[fn], ctx, ln)
            call = [m.Call(file=f, line=ln, target=fn, args=", ".join(self.py(a, ctx) for a in e.args))]
            return pre + ([say] if say is not None else []) + call
        if fn == "show_message" and e.args:
            text = gml.const_value(e.args[0])
            if isinstance(text, str):
                return pre + [m.Say(file=f, line=ln, who=None, text=text)]
        if fn in ROOM_GOTO:
            return pre + [self.room_jump(e, ctx, ln)]
        if fn in GAME_ENDS:
            return pre + [m.Python(file=f, line=ln, code=GAME_END)]
        flow = self.flow_call(e, ctx, statement=True)
        if flow:
            return pre + flow
        return pre + [self.other_stmt(n, ctx)]

    def flow_call(self, e: gml.Call, ctx: Ctx, statement: bool) -> list[m.Stmt]:
        fn = e.func.name
        f, ln = ctx.file, e.line or 0
        args = ", ".join(self.py(a, ctx) for a in e.args)
        if fn in INSTANCE_CREATE and len(e.args) > INSTANCE_CREATE[fn]:
            obj = _asset_name(e.args[INSTANCE_CREATE[fn]])
            label = self.label_of_event(obj, "Create_0") if obj else None
            return [m.Call(file=f, line=ln, target=label)] if label else []
        if fn == "event_user" and e.args and ctx.self_obj:
            num = gml.const_value(e.args[0])
            label = self.label_of_event(ctx.self_obj, f"Other_{10 + int(num)}") if isinstance(num, (int, float)) \
                else None
            return [m.Call(file=f, line=ln, target=label)] if label else []
        if fn == "event_inherited" and ctx.self_obj and ctx.event:
            parent = self._defining_parent(ctx)
            label = self.label_of_event(parent, ctx.event) if parent else None
            return [m.Call(file=f, line=ln, target=label)] if label else []
        if fn == "script_execute" and e.args:
            name = _asset_name(e.args[0])
            if name in self.functions:
                return [m.Call(file=f, line=ln, target=name, args=args)]
            return []
        if fn in self.functions and (fn not in self.dialog_funcs or not statement):
            return [m.Call(file=f, line=ln, target=fn, args=args)]
        return []

    def _defining_parent(self, ctx: Ctx) -> str | None:
        """El padre del objeto dueño del código que se traduce (para `event_inherited`)."""
        cur = ctx.self_obj
        for obj in self._ancestors(ctx.self_obj):
            if self.own_events.get(obj, {}).get(ctx.event) == ctx.file:
                cur = obj
                break
        return self.objects.get(cur, {}).get("parent")

    def _ancestors(self, obj: str | None) -> list[str]:
        out, seen = [], set()
        while obj and obj not in seen and obj in self.objects:
            seen.add(obj)
            out.append(obj)
            obj = self.objects[obj].get("parent")
        return out

    def room_jump(self, e: gml.Call, ctx: Ctx, ln: int) -> m.Stmt:
        fn = e.func.name
        f = ctx.file
        room = ctx.room
        if room is None and ctx.self_obj:
            rooms = self.obj_rooms.get(ctx.self_obj, [])
            if len(rooms) == 1 and ctx.self_obj not in self.created and \
                    not self.objects.get(ctx.self_obj, {}).get("persistent"):
                room = rooms[0]
        if fn == "room_goto" and e.args:
            target = _asset_name(e.args[0])
            if target in self.room_set:
                return m.Jump(file=f, line=ln, target=target)
            return m.Jump(file=f, line=ln, target=gml.fmt_expr(e), expression=True)
        if room is not None and room in self.room_order:
            i = self.room_order.index(room)
            j = {"room_goto_next": i + 1, "room_goto_previous": i - 1, "room_restart": i}[fn]
            if 0 <= j < len(self.room_order):
                return m.Jump(file=f, line=ln, target=self.room_order[j])
        return m.Jump(file=f, line=ln, target=gml.fmt_expr(e), expression=True)

    # ------------------------------------------------------------------ diálogo
    def dialog_say(self, e: gml.Call, info: dict, ctx: Ctx, ln: int) -> m.Say | None:
        args = [gml.const_value(a) for a in e.args]
        ti = info.get("text_arg") or 0
        text = args[ti] if ti < len(args) else None
        if not isinstance(text, str):
            human = [a for a in args if is_human(a)]
            text = max(human, key=len) if human else None
        if not isinstance(text, str):
            return None
        who = None
        si = info.get("speaker_arg")
        if si is not None and si < len(args) and isinstance(args[si], str) and args[si].strip():
            who = args[si].strip()
        return self.say(text, who, ctx, ln)

    def array_say(self, n: gml.Assign, ctx: Ctx) -> m.Say | None:
        if not self.dialog_arrays or n.op != "=":
            return None
        text = gml.const_value(n.value)
        if not isinstance(text, str) or _array_base(n.target) not in self.dialog_arrays:
            return None
        idx = gml.const_value(n.target.index[0]) if isinstance(n.target, gml.Index) and n.target.index else None
        who = ctx.speakers.get(int(idx)) if isinstance(idx, (int, float)) and not isinstance(idx, bool) else None
        if who:
            self.stats["speaker_from_array"] += 1
        return self.say(text, who, ctx, n.line)

    def say(self, text: str, who: str | None, ctx: Ctx, ln: int) -> m.Say:
        if who is None:
            mt = _SPEAKER_PREFIX.match(text)
            if mt:
                who, text = mt.group(1), mt.group(2)
        self.stats["say"] += 1
        return m.Say(file=ctx.file, line=ln, who=who, text=text, who_literal=who is not None)

    # ------------------------------------------------------------------ labels
    def code_label(self, code: str, title: str, kind: str, ctx: Ctx, body: gml.Node | None = None) -> m.Label:
        tree = self.trees[code] if body is None else body
        lb = m.Label(file=code, line=1, name=ctx.label, title=title, kind=kind)
        lb.block = self.stmts(tree, ctx)
        if not _ends(lb.block):
            lb.block.append(m.Return(file=code, line=_last_line(lb.block)))
        return lb

    def event_ctx(self, obj: str, event: str, code: str) -> Ctx:
        other = event.split("_", 1)[1] if event.startswith("Collision_") else None
        return Ctx(file=code, label=code, self_obj=obj, other=other if other in self.objects else None, event=event)

    def convert_objects(self) -> dict[str, list[m.Stmt]]:
        """Un label por cada evento con código (el del objeto, no los heredados: esos se llaman por su dueño)."""
        groups: dict[str, list[m.Stmt]] = defaultdict(list)
        for obj, evs in self.own_events.items():
            for event, code in sorted(evs.items()):
                ctx = self.event_ctx(obj, event, code)
                lb = self.code_label(code, f"{obj}: {event_title(event)}", "page", ctx)
                groups[f"objects/{obj}"].append(lb)
        return groups

    def convert_functions(self) -> dict[str, list[m.Stmt]]:
        groups: dict[str, list[m.Stmt]] = defaultdict(list)
        for fname, (code, fn) in self.functions.items():
            if fn is None:  # script viejo: el script es la función
                params = {f"argument{i}": f"argument{i}" for i in range(16)}
                ctx = Ctx(file=code, label=fname, params=params)
                lb = self.code_label(code, f"{fname}()", "common", ctx)
            else:
                ctx = Ctx(file=code, label=fname, params={p: p for p, _ in fn.params})
                owner = self.entry_info.get(code, {}).get("owner")
                if owner in self.objects:
                    ctx.self_obj = owner
                lb = self.code_label(code, f"{fname}()", "common", ctx, body=fn.body)
                lb.line = fn.line or 1
            groups[_function_group(code)].append(lb)
        return groups

    def convert_rooms(self) -> list[dict]:
        files = []
        room_codes = defaultdict(list)
        for name in self.trees:
            if name.startswith("gml_RoomCC_"):
                room = _room_of(name[len("gml_RoomCC_"):], self.room_set)
                if room:
                    room_codes[room].append(name)
        first = self.room_order[0] if self.room_order else None
        for rm_name in self.rooms:
            room = self.room_data.get(rm_name) or {}
            path = f"rooms/{rm_name}"
            hub_file = f"room:{rm_name}"
            hub = m.Label(file=hub_file, line=0, name=rm_name, title=room.get("caption") or rm_name, kind="map")
            stmts: list[m.Stmt] = [hub]
            hub.block.append(m.Python(file=hub_file, line=0, code=f"room = {json.dumps(rm_name)}"))
            objs: list[str] = []
            for inst in room.get("instances") or []:
                if inst.get("object") in self.objects and inst["object"] not in objs:
                    objs.append(inst["object"])
            # al entrar: Create de cada instancia, código de creación de las instancias y de la room, Room Start
            for obj in objs:
                lb = self.label_of_event(obj, "Create_0")
                if lb:
                    hub.block.append(m.Call(file=hub_file, line=0, target=lb))
            for code in room_codes.get(rm_name, []):
                ctx = Ctx(file=code, label=code, room=rm_name)
                stmts.append(self.code_label(code, f"{rm_name}: código de creación de una instancia", "page", ctx))
                hub.block.append(m.Call(file=hub_file, line=0, target=code))
            rc = f"gml_Room_{rm_name}_Create"
            if rc in self.trees:
                ctx = Ctx(file=rc, label=rc, room=rm_name)
                stmts.append(self.code_label(rc, f"{rm_name}: código de creación", "page", ctx))
                hub.block.append(m.Call(file=hub_file, line=0, target=rc))
            starts = ["Other_4"] + (["Other_2"] if rm_name == first else [])
            for obj in objs:
                for ev in starts:
                    lb = self.label_of_event(obj, ev)
                    if lb:
                        hub.block.append(m.Call(file=hub_file, line=0, target=lb))
            # después: lo que "elige" el jugador, como en los mapas de RPG Maker. Va en otra label para que, después
            # de cada evento, se vuelva a elegir sin repetir lo de la entrada (los Create)
            loop_name = f"{rm_name}__eventos"
            loop = m.Label(file=hub_file, line=0, name=loop_name, title=f"{room.get('caption') or rm_name}: eventos",
                           kind="loop")
            menu = m.Menu(file=hub_file, line=0, kind="map")
            insts_of: dict[str, list[dict]] = defaultdict(list)
            for inst in room.get("instances") or []:
                if inst.get("object"):
                    insts_of[inst["object"]].append({"id": inst.get("id"), "x": inst.get("x"), "y": inst.get("y")})
            for obj in objs:
                for ev, code in sorted(self.events.get(obj, {}).items(), key=lambda kv: _event_order(kv[0])):
                    if ev.startswith(("Create", "CleanUp")) or ev in ("Other_2", "Other_4") or _is_user_event(ev):
                        continue  # ya corrieron al entrar, o se llaman con event_user
                    if not self.meaningful.get(code):
                        continue
                    ref = {"room": rm_name, "object": obj, "event": ev, "trigger": event_trigger(ev),
                           "instances": insts_of.get(obj, [])}
                    menu.choices.append(m.MenuChoice(line=0, text=f"{obj}: {event_title(ev)}", ref=ref,
                                                     block=[m.Call(file=hub_file, line=0, target=code),
                                                            m.Jump(file=hub_file, line=0, target=loop_name)]))
            if menu.choices:
                hub.block.append(m.Jump(file=hub_file, line=0, target=loop_name))
                loop.block.append(menu)
                stmts.insert(1, loop)
            else:
                hub.block.append(m.Other(file=hub_file, line=0, keyword="gml",
                                         text="(ningún evento de esta room cambia algo que el análisis siga)"))
            files.append({"path": path, "stmts": stmts, "title": room.get("caption") or rm_name})
        return files

    def run(self) -> None:
        self.load()
        if not self.trees:
            return
        self.scan()
        objects = self.convert_objects()
        functions = self.convert_functions()
        for group in (*objects.values(), *functions.values()):
            for lb in group:
                self.meaningful[lb.file] = _meaningful(lb.block)
        rooms = self.convert_rooms()
        # inicio: la primera room del orden
        start = m.Label(file="system", line=0, name="start", title="Nueva partida", kind="start")
        if self.room_order:
            start.block.append(m.Jump(file="system", line=0, target=self.room_order[0]))
        self.files.append({"path": "system", "stmts": [start], "title": "Inicio"})
        self.files += rooms
        for path, stmts in sorted({**objects, **functions}.items()):
            self.files.append({"path": path, "stmts": stmts, "title": path.split("/", 1)[-1]})
        unknown_jumps = sum(1 for f in self.files for st in _walk_stmts(f["stmts"])
                            if isinstance(st, m.Jump) and st.expression)
        if unknown_jumps:
            self.warn(f"{unknown_jumps} cambios de room no se pueden seguir (la room se calcula al jugar o el objeto "
                      "está en varias rooms).", "info")


# ====================================================================== utilidades
def _paren(text: str, p: int, prec: int) -> str:
    return f"({text})" if p < prec else text


def _asset_name(e: gml.Node | None) -> str | None:
    if isinstance(e, gml.Const) and e.kind == "asset":
        return str(e.value)
    if isinstance(e, gml.Name):
        return e.name
    return None


def _array_base(t: gml.Node) -> str | None:
    """`global.msg[0]` → "global.msg"; `msg[i]` → "msg"."""
    if not isinstance(t, gml.Index):
        return None
    base = t.obj
    if isinstance(base, gml.Name):
        return base.name
    if isinstance(base, gml.Field) and isinstance(base.obj, gml.Name):
        return f"{base.obj.name}.{base.name}"
    return None


def _is_user_event(ev: str) -> bool:
    kind, _, num = ev.partition("_")
    return kind == "Other" and num.isdigit() and 10 <= int(num) <= 25


def _function_group(code: str) -> str:
    for prefix, group in (("gml_GlobalScript_", "scripts/"), ("gml_Script_", "scripts/"), ("gml_Object_", "objects/"),
                          ("gml_Room_", "rooms/")):
        if code.startswith(prefix):
            return group + code[len(prefix):]
    return "code/" + code


def _room_of(rest: str, rooms: set[str]) -> str | None:
    best = None
    for i in range(len(rest)):
        if rest[i] == "_" and rest[:i] in rooms and (best is None or i > len(best)):
            best = rest[:i]
    return best


def _event_order(ev: str) -> tuple:
    order = ["Step", "Collision", "Keyboard", "KeyPress", "KeyRelease", "Mouse", "Alarm", "Other", "Draw", "Destroy"]
    kind = ev.split("_", 1)[0]
    return (order.index(kind) if kind in order else 99, ev)


def _ends(stmts: list[m.Stmt]) -> bool:
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, (m.Jump, m.Return)):
        return True
    if isinstance(last, m.If) and last.entries and last.entries[-1].condition is None:
        return all(_ends(e.block) for e in last.entries)
    return isinstance(last, m.Python) and last.code == GAME_END


def _last_line(stmts: list[m.Stmt]) -> int:
    return max((s.line for s in _walk_stmts(stmts)), default=1)


def _walk_stmts(stmts: list[m.Stmt]):
    for s in stmts:
        yield s
        if isinstance(s, (m.Label, m.While)):
            yield from _walk_stmts(s.block)
        elif isinstance(s, m.If):
            for e in s.entries:
                yield from _walk_stmts(e.block)
        elif isinstance(s, m.Menu):
            for c in s.choices:
                yield from _walk_stmts(c.block)


def _meaningful(stmts: list[m.Stmt]) -> bool:
    """¿El evento hace algo que el análisis sigue (diálogo, saltos, llamadas, variables)?"""
    return any(isinstance(s, (m.Say, m.Jump, m.Call, m.Python, m.Menu)) for s in _walk_stmts(stmts))


def convert(gm) -> dict:
    cv = Converter(gm)
    cv.run()
    return {"files": cv.files, "warnings": cv.warnings, "dialog": cv.dialog, "says": cv.stats["say"]}
