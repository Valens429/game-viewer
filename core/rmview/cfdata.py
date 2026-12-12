"""Clickteam Fusion → modelo del visor: cada frame es una "label" con sus textos, sus saltos y sus eventos.

Cómo se traduce (nunca se ejecuta nada del juego):
- Cada frame es una label `frame_<n>` (n = posición en el archivo). El primero que se juega es el de `start`.
- Los textos de los objetos de texto colocados en el frame son las líneas del guion.
- Cada grupo de eventos es un `if` con sus condiciones; sus acciones se traducen cuando se sabe qué son: saltar de
  frame (`Ir al frame`, siguiente, anterior), terminar, cambiar un contador, escribir un texto. Los saltos
  siguen el orden de juego de la aplicación (la lista de frames del storyboard), no el del archivo.
- Un grupo que salta al hacer clic en una zona es una opción de menú: su texto sale del texto o del objeto que hay
  dentro de la zona.

Qué es cada condición y cada acción se deduce de los datos de juegos reales: solo se nombran las que están claras;
el resto se muestra como "condición tipo/número" con sus parámetros.
"""

from __future__ import annotations

import re
import struct

from . import cfevents as ev
from . import model as m
from .cfwin import CfGame

KEYS = {8: "Retroceso", 9: "Tab", 13: "Enter", 16: "Mayús", 17: "Ctrl", 18: "Alt", 27: "Esc", 32: "Espacio",
        37: "←", 38: "↑", 39: "→", 40: "↓", 46: "Supr"}
COMPARE = ["=", "≠", "≤", "<", "≥", ">"]
PY_COMPARE = ["==", "!=", "<=", "<", ">=", ">"]
ZONE_PARAM = 19
KEY_PARAM = 14
TIME_PARAM = 2


def key_name(vk: int) -> str:
    if vk in KEYS:
        return KEYS[vk]
    if 48 <= vk <= 90:
        return chr(vk)
    if 112 <= vk <= 135:
        return f"F{vk - 111}"
    return f"tecla {vk}"


def slug(name: str) -> str:
    return re.sub(r"\W+", "_", name).strip("_") or "x"


class Converter:
    def __init__(self, cf: CfGame):
        self.cf = cf
        self.order = cf.play_order()
        self.files: list[dict] = []
        self.warnings: list[dict] = []
        self.unknown: set[tuple[str, int, int]] = set()

    # ---------------------------------------------------------------- textos
    def obj_name(self, handle: int) -> str:
        o = self.cf.objects.get(handle)
        return (o.name if o and o.name else f"objeto {handle}")

    def expr_text(self, p: ev.Param) -> str:
        op, toks = ev.expression(p.data, self.cf.unicode)
        parts = []
        for typ, num, val in toks:
            if typ == -1 and num == 0:
                parts.append(str(val))
            elif typ == -1 and num == 3:
                parts.append(f'"{val}"')
            elif typ == 0 and num in (2, 4, 6, 8):
                parts.append({2: "+", 4: "-", 6: "*", 8: "/"}[num])
            elif typ > 0 and isinstance(val, bytes):
                parts.append(f"{self.obj_name(struct.unpack_from('<H', val)[0]) if len(val) >= 2 else '?'}[{num}]")
            else:
                parts.append(f"‹{typ}.{num}›")
        return " ".join(parts) or "…"

    def literals(self, a: ev.Item) -> list[str]:
        """Los textos escritos a mano en los parámetros de una acción."""
        out = []
        for p in a.params:
            if p.code in (ev.P_EXPRESSION, 45):
                _, toks = ev.expression(p.data, self.cf.unicode)
                out += [str(v) for t, n, v in toks if t == -1 and n == 3 and str(v).strip()]
        return out

    def zone(self, c: ev.Item) -> tuple[int, int, int, int] | None:
        for p in c.params:
            if p.code == ZONE_PARAM and len(p.data) >= 8:
                return struct.unpack_from("<hhhh", p.data)
        return None

    # ---------------------------------------------------------- condiciones
    def cond_text(self, c: ev.Item) -> str:
        t, n = c.type, c.num
        if (t, n) == (-3, -1):
            return "inicio del frame"
        if (t, n) == (-6, -1):
            keys = [struct.unpack_from("<I", p.data)[0] for p in c.params if p.code == KEY_PARAM and len(p.data) >= 4]
            return f"se pulsa {key_name(keys[0])}" if keys else "se pulsa una tecla"
        if (t, n) == (-6, -6):
            z = self.zone(c)
            return f"clic en la zona {z}" if z else "clic en una zona"
        if (t, n) == (-4, -7):
            ms = [struct.unpack_from("<I", p.data)[0] for p in c.params if p.code == TIME_PARAM and len(p.data) >= 4]
            return f"temporizador {ms[0] / 1000:g} s" if ms else "temporizador"
        if (t, n) == (7, -81):
            ex = next((p for p in c.params if p.code == ev.P_COMPARISON), None)
            if ex:
                op = ev.expression(ex.data, self.cf.unicode)[0]
                return f"{self.obj_name(c.obj)} {COMPARE[op] if op < 6 else '?'} {self.expr_text(ex)}"
        if (t, n) == (-1, -3) and len(c.params) >= 2:
            op = ev.expression(c.params[1].data, self.cf.unicode)[0]
            return f"{self.expr_text(c.params[0])} {COMPARE[op] if op < 6 else '?'} {self.expr_text(c.params[1])}"
        self.unknown.add(("condición", t, n))
        return f"condición {t}/{n} en {self.obj_name(c.obj)}"

    def py_cond(self, c: ev.Item) -> str | None:
        """La condición en la sintaxis que entiende el analizador (solo las que comparan valores)."""
        if (c.type, c.num) == (7, -81):
            ex = next((p for p in c.params if p.code == ev.P_COMPARISON), None)
            if ex:
                op = ev.expression(ex.data, self.cf.unicode)[0]
                return f"{self.var(c.obj)} {PY_COMPARE[op] if op < 6 else '=='} {self.expr_text(ex)}"
        return None

    def var(self, handle: int) -> str:
        return "contador_" + slug(self.obj_name(handle))

    # -------------------------------------------------------------- saltos
    def jump_target(self, a: ev.Item, here: int) -> str | None:
        n = len(self.order)
        pos = self.order.index(here) if here in self.order else None
        if (a.type, a.num) == (-3, 0) and pos is not None and pos + 1 < n:
            return f"frame_{self.order[pos + 1]}"
        if (a.type, a.num) == (-3, 1) and pos is not None and pos > 0:
            return f"frame_{self.order[pos - 1]}"
        if (a.type, a.num) == (-3, 2):
            for p in a.params:
                if p.code == ev.P_FRAME and len(p.data) >= 2:
                    k = struct.unpack_from("<H", p.data)[0]
                    return f"frame_{self.order[k]}" if k < n else None
        return None

    # ------------------------------------------------------------- acciones
    def action(self, a: ev.Item, f: str, here: int, line: int) -> list[m.Stmt]:
        out: list[m.Stmt] = []
        jump = self.jump_target(a, here)
        if jump:
            return [m.Jump(file=f, line=line, target=jump)]
        t, n = a.type, a.num
        if (t, n) == (-3, 4):
            return [m.Python(file=f, line=line, code="game_end()")]
        if t == 7 and n in (80, 81, 82):
            ex = next((p for p in a.params if p.code == ev.P_EXPRESSION), None)
            if ex:
                op = {80: "=", 81: "+=", 82: "-="}[n]
                return [m.Python(file=f, line=line, code=f"{self.var(a.obj)} {op} {self.expr_text(ex)}")]
        for text in self.literals(a):
            out.append(m.Say(file=f, line=line, who=self.obj_name(a.obj) if t > 0 else None, text=text,
                             who_literal=t > 0))
        return out

    # --------------------------------------------------------------- frames
    def frame(self, index: int) -> m.Label:
        cf, fr = self.cf, self.cf.frames[index]
        f = f"frames/{index + 1:02d} {fr.name}"
        label = m.Label(file=f, line=1, name=f"frame_{index}", title=fr.name, kind="map")
        view = cf.frame_view(index) or {"instances": []}
        seen: set[str] = set()
        texts = sorted((i for i in view["instances"] if i["text"] and i["text"].strip()), key=lambda i: (i["y"], i["x"]))
        zones: list[tuple[tuple[int, int, int, int], str]] = []
        for i in texts:
            for para in i["text"].replace("\r", "").split("\n"):
                if para.strip() and para not in seen:
                    seen.add(para)
                    label.block.append(m.Say(file=f, line=1, who=None, text=para.strip()))
        for i in view["instances"]:
            w, h = i["w"] or 0, i["h"] or 0
            name = (i["text"] or "").strip().split("\n")[0] or i["name"] or ""
            if name:
                zones.append(((i["x"], i["y"], i["x"] + w, i["y"] + h), name))
        groups = cf.frame_groups(index)
        menu = m.Menu(file=f, line=1, kind="choice")
        for gi, g in enumerate(groups):
            line = gi + 2
            body: list[m.Stmt] = []
            for a in g.actions:
                body += self.action(a, f, index, line)
            if not body:
                continue
            clicks = [c for c in g.conditions if (c.type, c.num) == (-6, -6)]
            jumps = [s for s in body if isinstance(s, m.Jump)]
            if clicks and jumps and len(g.conditions) == 1:  # una opción de menú
                z = self.zone(clicks[0])
                text = self.zone_text(z, zones) or f"zona {z}"
                menu.choices.append(m.MenuChoice(line=line, text=text, block=body))
                continue
            cond = " and ".join(filter(None, (self.py_cond(c) for c in g.conditions)))
            text = " y ".join(self.cond_text(c) for c in g.conditions) or "siempre"
            label.block.append(m.If(file=f, line=line, entries=[m.IfEntry(line=line, condition=cond or f"'{text}'", block=body)]))
        if menu.choices:
            label.block.append(menu)
        if self._leaves(label.block):  # el frame sigue activo esperando eventos: no es un final
            label.block.append(m.Jump(file=f, line=len(groups) + 2, target=label.name))
        return label

    def _leaves(self, block: list[m.Stmt]) -> bool:
        """¿Algún grupo del frame salta a otro frame (o termina el juego)?"""
        for st in block:
            if isinstance(st, m.Jump) and st.target.startswith("frame_"):
                return True
            if isinstance(st, m.If) and any(self._leaves(e.block) for e in st.entries):
                return True
            if isinstance(st, m.Menu) and any(self._leaves(c.block) for c in st.choices):
                return True
            if isinstance(st, m.Python) and "game_end" in st.code:
                return True
        return False

    @staticmethod
    def zone_text(z, zones) -> str | None:
        if not z:
            return None
        x1, y1, x2, y2 = z
        best = None
        for (bx1, by1, bx2, by2), name in zones:
            cx, cy = (bx1 + bx2) / 2, (by1 + by2) / 2
            if x1 <= cx <= x2 and y1 <= cy <= y2 and not name.startswith("Active"):
                best = best or name
        return best

    def run(self) -> None:
        if not self.cf.frames:
            return
        start = m.Label(file="system", line=0, name="start", title="Nueva partida", kind="start")
        start.block.append(m.Jump(file="system", line=0, target=f"frame_{self.order[0]}"))
        self.files.append({"path": "system", "stmts": [start], "title": "Inicio"})
        for i in range(len(self.cf.frames)):
            try:
                lb = self.frame(i)
            except (struct.error, IndexError, ValueError) as exc:
                self.warnings.append({"level": "warning", "file": self.cf.frames[i].name, "line": None,
                                      "message": f"No se pudieron leer los eventos del frame {i + 1}: {exc}"})
                continue
            self.files.append({"path": lb.file, "stmts": [lb], "title": self.cf.frames[i].name})
        if self.unknown:
            kinds = sorted(self.unknown)[:12]
            self.warnings.append({"level": "info", "file": None, "line": None,
                                  "message": "Hay condiciones y acciones de Fusion que todavía no se reconocen y se "
                                             "muestran como tipo/número: "
                                             + ", ".join(f"{k} {t}/{n}" for k, t, n in kinds)})


def convert(cf: CfGame) -> dict:
    cv = Converter(cf)
    cv.run()
    return {"files": cv.files, "warnings": cv.warnings}


# ------------------------------------------------------------------ vista "Eventos" (como el editor de eventos de Fusion)
SYSTEM_COLUMNS = {-1: "Especial", -2: "Sonidos", -3: "Storyboard", -4: "Temporizador", -5: "Crear objetos",
                  -6: "Ratón y teclado", -7: "Jugador 1", -8: "Jugador 2", -9: "Jugador 3", -10: "Jugador 4"}
ACTION_NAMES = {
    (-3, 0): "Ir al siguiente frame", (-3, 1): "Ir al frame anterior", (-3, 4): "Terminar la aplicación",
    (-3, 14): "Reiniciar el frame",
}
OBJECT_ACTIONS = {26: "Ocultar", 27: "Mostrar"}
COUNTER_ACTIONS = {80: "Poner el valor", 81: "Sumar", 82: "Restar"}


class EventsView(Converter):
    """Lo mismo que `Converter`, pero para dibujar la tabla de eventos de un frame."""

    def frame_name(self, k: int) -> str:
        return self.cf.frames[k].name if 0 <= k < len(self.cf.frames) else f"frame {k + 1}"

    def column_key(self, it: ev.Item) -> str:
        return f"s{it.type}" if it.type < 0 else f"o{it.obj}"

    def action_label(self, a: ev.Item) -> str:
        t, n = a.type, a.num
        if (t, n) == (-3, 2):
            for p in a.params:
                if p.code == ev.P_FRAME and len(p.data) >= 2:
                    k = struct.unpack_from("<H", p.data)[0]
                    return f"Ir al frame «{self.frame_name(self.order[k] if k < len(self.order) else k)}»"
            return "Ir a un frame"
        if (t, n) in ACTION_NAMES:
            return ACTION_NAMES[(t, n)]
        lits = self.literals(a)
        if t >= 2 and n in OBJECT_ACTIONS and not a.params:
            return OBJECT_ACTIONS[n]
        if t == 7 and n in COUNTER_ACTIONS:
            ex = next((p for p in a.params if p.code == ev.P_EXPRESSION), None)
            return f"{COUNTER_ACTIONS[n]} {self.expr_text(ex)}" if ex else COUNTER_ACTIONS[n]
        if t == 3 and n == 88 and lits:
            return "Cambiar el texto a «" + lits[0] + "»"
        if t == -2 and n == 4 and a.params:
            name = a.params[0].data[4:].decode("utf-16le", "ignore").split("\0")[0] if self.cf.unicode else ""
            return f"Reproducir el sonido «{name}»" if name else "Reproducir un sonido"
        if t == -1 and n == 2 and a.params:
            raw = a.params[0].data[2:]
            name = raw.decode("utf-16le", "ignore").split("\0")[0] if self.cf.unicode else ""
            return f"Ejecutar el programa «{name}»" if name else "Ejecutar un programa"
        if lits:
            return f"acción {t}/{n}: «{lits[0]}»"
        return f"acción {t}/{n}"

    def build(self, index: int) -> dict:
        cf = self.cf
        groups = cf.frame_groups(index)
        view = cf.frame_view(index) or {"instances": []}
        cols: dict[str, dict] = {}

        def add_sys(t: int) -> None:
            cols.setdefault(f"s{t}", {"key": f"s{t}", "name": SYSTEM_COLUMNS.get(t, f"Sistema {t}"), "kind": "sys",
                                       "image": None})

        def add_obj(h: int) -> None:
            if f"o{h}" in cols:
                return
            o = cf.objects.get(h)
            im = cf._images.get(o.image) if o and o.image is not None else None
            cols[f"o{h}"] = {"key": f"o{h}", "name": self.obj_name(h), "kind": "obj",
                             "type": o.type_name if o else None, "image": f"images/{im.handle}.png" if im else None}

        def marker(g) -> int:
            """-10: abre un grupo (con su título), -11: lo cierra, 0: un evento normal."""
            first = g.conditions[0] if g.conditions else None
            return first.num if first and first.type == -1 and first.num in (-10, -11) else 0

        real = [g for g in groups if not marker(g)]
        for g in real:
            for it in g.conditions + g.actions:
                if it.type < 0:
                    add_sys(it.type)
        for i in view["instances"]:
            add_obj(i["object"])
        for g in real:
            for it in g.conditions + g.actions:
                if it.type >= 0:
                    add_obj(it.obj)
        order = sorted((c for c in cols.values() if c["kind"] == "sys"), key=lambda c: -int(c["key"][1:]))
        order += [c for c in cols.values() if c["kind"] == "obj"]
        # los grupos de Fusion (con título, plegables) se anidan: cada uno trae sus filas y sus subgrupos
        root: list[dict] = []
        stack: list[list[dict]] = [root]
        n = 0
        for g in groups:
            m = marker(g)
            if m == -10:
                title = ""
                for p in g.conditions[0].params:
                    if p.code == 38 and len(p.data) > 4:
                        raw = p.data[4:]
                        title = (raw.decode("utf-16le", "replace") if cf.unicode else raw.decode("cp1252", "replace")).split("\0", 1)[0]
                node = {"group": title or "(grupo)", "rows": []}
                stack[-1].append(node)
                stack.append(node["rows"])
            elif m == -11:
                if len(stack) > 1:
                    stack.pop()
            else:
                n += 1
                stack[-1].append({
                    "n": n,
                    "conditions": [{"text": self.cond_text(c), "col": self.column_key(c)} for c in g.conditions],
                    "actions": [{"text": self.action_label(a), "col": self.column_key(a)} for a in g.actions],
                })
        return {"index": index, "name": cf.frames[index].name, "columns": order, "rows": root, "total": n}


def frame_events(cf: CfGame, index: int) -> dict | None:
    if not 0 <= index < len(cf.frames):
        return None
    return EventsView(cf).build(index)
