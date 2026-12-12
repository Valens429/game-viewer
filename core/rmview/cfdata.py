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
# Los parámetros con un índice (valor global, valor o texto alterable, párrafo) lo guardan en los dos primeros bytes.
TEXT_PARAM = 45


def letter(i: int) -> str:
    """Los valores y textos de Fusion se llaman A, B, C… Z, AA…"""
    return (letter(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def seconds(ms: int) -> str:
    return f"{ms / 1000:g} s"


# marcas de una expresión (tipo -1): paréntesis, comas y la función RRandom(
EXPRESSION_MARKS = {-3: ",", -2: ")", -1: "(", 47: "salto de línea", 65: "RRandom("}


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
        self.handles = cf.frame_handles()
        self.extensions = cf.extension_names()
        self.files: list[dict] = []
        self.warnings: list[dict] = []
        self.unknown: set[tuple[str, int, int]] = set()

    # ---------------------------------------------------------------- textos
    def obj_name(self, handle: int) -> str:
        o = self.cf.objects.get(handle)
        return (o.name if o and o.name else f"objeto {handle}")

    def extension(self, handle: int) -> str:
        o = self.cf.objects.get(handle)
        return self.extensions.get(o.type, "") if o else ""

    def expr_text(self, p: ev.Param) -> str:
        _, toks = ev.expression(p.data, self.cf.unicode)
        parts = []
        for typ, num, val in toks:
            if typ == -1 and num == 0:
                parts.append(str(val))
            elif typ == -1 and num == 3:
                parts.append(f'"{val}"')
            elif typ == 0 and num in (2, 4, 6, 8):
                parts.append({2: "+", 4: "-", 6: "*", 8: "/"}[num])
            elif typ == -1 and num in EXPRESSION_MARKS:
                parts.append(EXPRESSION_MARKS[num])
            elif typ == -1 and num == 24 and isinstance(val, bytes) and len(val) >= 2:
                parts.append(f"Valor global {letter(struct.unpack_from('<H', val)[0])}")
            elif typ > 0 and isinstance(val, bytes) and len(val) >= 2:
                parts.append(self.object_expr(typ, num, val))
            else:
                parts.append(f"‹{typ}.{num}›")
        return " ".join(parts) or "…"

    def object_expr(self, typ: int, num: int, val: bytes) -> str:
        """Un dato de un objeto dentro de una expresión (su posición, un valor, lo que hay en una caja de texto)."""
        handle = struct.unpack_from("<H", val)[0]
        name = self.obj_name(handle)
        index = letter(struct.unpack_from("<H", val, 4)[0]) if len(val) >= 6 else "?"
        if typ == 7 and num == 80:
            return name
        if (self.extension(handle), num) == ("kcedit", 80):
            return f"texto de «{name}»"
        if (self.extension(handle), num) == ("kcedit", 86):
            return f"valor de «{name}»"
        if num == 11:
            return f"X de «{name}»"
        if num == 16:
            return f"valor {index} de «{name}»"
        if num == 19:
            return f"texto {index} de «{name}»"
        return f"{name}[{num}]"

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
    @staticmethod
    def param(it: ev.Item, *codes: int) -> ev.Param | None:
        return next((p for p in it.params if p.code in codes), None)

    def number(self, it: ev.Item, code: int) -> int:
        p = self.param(it, code)
        return struct.unpack_from("<H", p.data)[0] if p and len(p.data) >= 2 else 0

    def text_of(self, it: ev.Item) -> str:
        """El texto de un parámetro (nombre de un bucle o de un evento de temporizador)."""
        p = self.param(it, TEXT_PARAM)
        return self.expr_text(p).strip('"') if p else "?"

    def time_of(self, it: ev.Item) -> str:
        p = self.param(it, TIME_PARAM)
        if p and len(p.data) >= 4:
            return seconds(struct.unpack_from("<I", p.data)[0])
        p = self.param(it, ev.P_EXPRESSION)
        return f"{self.expr_text(p)} ms" if p else "?"

    def comparison(self, it: ev.Item) -> str:
        """El operador y el valor de una comparación: "≥ 5"."""
        p = self.param(it, ev.P_COMPARISON, 46)
        if not p:
            return ""
        op = ev.expression(p.data, self.cf.unicode)[0]
        return f"{COMPARE[op] if op < 6 else '?'} {self.expr_text(p)}"

    def target_name(self, it: ev.Item) -> str:
        """El otro objeto de un clic o una colisión (parámetro "objeto": lista, handle y tipo)."""
        p = self.param(it, ev.P_OBJECT)
        return self.obj_name(struct.unpack_from("<H", p.data, 2)[0]) if p and len(p.data) >= 4 else "?"

    def cond_text(self, c: ev.Item) -> str:
        text = self.plain_cond(c)
        if text is None:
            self.unknown.add(("condición", c.type, c.num))
            text = f"condición {c.type}/{c.num}" + (f" en {self.obj_name(c.obj)}" if c.type >= 0 else "")
        return f"NO ({text})" if c.negated else text

    def plain_cond(self, c: ev.Item) -> str | None:
        t, n = c.type, c.num
        if t == -1:
            if n == -1:
                return "siempre"
            if n == -3 and len(c.params) >= 2:
                op = ev.expression(c.params[1].data, self.cf.unicode)[0]
                return f"{self.expr_text(c.params[0])} {COMPARE[op] if op < 6 else '?'} {self.expr_text(c.params[1])}"
            if n == -6:
                return "ejecutar este evento una sola vez"
            if n == -12:
                return "el grupo se activa"
            if n == -16:
                return f"en el bucle «{self.text_of(c)}»"
            if n in (-28, -30, -32):
                return f"Valor global {letter(self.number(c, 49))} {self.comparison(c)}"
        if (t, n) == (-3, -1):
            return "inicio del frame"
        if (t, n) == (-4, -1):
            return f"el temporizador pasa de {self.time_of(c)}"
        if (t, n) == (-4, -6):
            return f"evento de temporizador «{self.text_of(c)}»"
        if (t, n) == (-4, -7):
            return f"el temporizador es igual a {self.time_of(c)}"
        if (t, n) == (-4, -8):
            return f"cada {self.time_of(c)}"
        if (t, n) == (-6, -1):
            p = self.param(c, KEY_PARAM)
            if p and len(p.data) >= 4:
                return f"se pulsa {key_name(struct.unpack_from('<I', p.data)[0])}"
            return "se pulsa una tecla"
        if (t, n) == (-6, -6):
            z = self.zone(c)
            return f"clic en la zona {z}" if z else "clic en una zona"
        if (t, n) == (-6, -7):
            return f"clic en «{self.target_name(c)}»"
        if t < 2:
            return None
        name = self.obj_name(c.obj)
        if (t, n) == (7, -81):
            return f"{name} {self.comparison(c)}"
        if (self.extension(c.obj), n) == ("kcbutton", -82):
            return f"se pulsa el botón «{name}»"
        if (self.extension(c.obj), n) == ("get", -81):
            return f"«{name}» termina la descarga"
        # condiciones que tienen todos los objetos
        if n == -14:
            return f"colisión entre «{name}» y «{self.target_name(c)}»"
        if n in (-24, -25):
            p = self.param(c, ev.P_EXPRESSION)
            flag = self.expr_text(p) if p else "?"
            return f"la bandera {flag} de «{name}» está {'encendida' if n == -25 else 'apagada'}"
        if n in (-27, -42):
            return f"valor {letter(self.number(c, 50))} de «{name}» {self.comparison(c)}"
        if n == -29:
            return f"«{name}» está visible"
        if n == -36:
            return f"texto {letter(self.number(c, 61))} de «{name}» {self.comparison(c)}"
        if n == -41:
            return f"por cada «{name}», bucle «{self.text_of(c)}»"
        return None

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
        n = len(self.cf.frames)
        if (a.type, a.num) == (-3, 0) and here + 1 < n:
            return f"frame_{here + 1}"
        if (a.type, a.num) == (-3, 1) and here > 0:
            return f"frame_{here - 1}"
        if (a.type, a.num) == (-3, 2):
            k = self.jump_frame(a)
            return f"frame_{k}" if k is not None else None
        return None

    def jump_frame(self, a: ev.Item) -> int | None:
        """El frame al que va un "Ir al frame" fijo (None si se calcula al jugar o no se encuentra)."""
        p = self.param(a, ev.P_FRAME)
        if not p or len(p.data) < 2:
            return None
        h = struct.unpack_from("<H", p.data)[0]
        k = self.handles[h] if h < len(self.handles) else None
        return k if k is not None and k < len(self.cf.frames) else None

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
        start.block.append(m.Jump(file="system", line=0, target="frame_0"))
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
            k = self.jump_frame(a)
            if k is not None:
                return f"Ir al frame «{self.frame_name(k)}» ({k + 1})"
            ex = self.param(a, ev.P_EXPRESSION)
            return f"Ir al frame número {self.expr_text(ex)}" if ex else "Ir a un frame"
        if (t, n) in ACTION_NAMES:
            return ACTION_NAMES[(t, n)]
        label = self.system_label(a) if t < 0 else self.object_label(a)
        if label:
            return label
        self.unknown.add(("acción", t, n))
        lits = self.literals(a)
        if lits:
            return f"acción {t}/{n}: «{lits[0]}»"
        return f"acción {t}/{n}"

    def value_of(self, a: ev.Item) -> str:
        p = self.param(a, ev.P_EXPRESSION)
        return self.expr_text(p) if p else "?"

    def system_label(self, a: ev.Item) -> str | None:
        t, n = a.type, a.num
        if t == -1:
            if n == 2 and a.params:
                raw = a.params[0].data[2:]
                name = raw.decode("utf-16le", "ignore").split("\0")[0] if self.cf.unicode else ""
                return f"Ejecutar el programa «{name}»" if name else "Ejecutar un programa"
            if n in (3, 27):
                return f"Poner Valor global {letter(self.number(a, 49))} en {self.value_of(a)}"
            if n == 31:
                return f"Sumar {self.value_of(a)} a Valor global {letter(self.number(a, 49))}"
            if n in (6, 7):
                return "Activar un grupo" if n == 6 else "Desactivar un grupo"
            if n == 14:
                return f"Empezar el bucle «{self.text_of(a)}» ({self.value_of(a)} veces)"
            if n == 15:
                return f"Detener el bucle «{self.text_of(a)}»"
            if n == 16:
                return f"Poner el índice del bucle «{self.text_of(a)}» en {self.value_of(a)}"
        if t == -2:
            if n == 1:
                return "Detener todos los sonidos"
            if n in (0, 4) and a.params:
                name = a.params[0].data[4:].decode("utf-16le", "ignore").split("\0")[0] if self.cf.unicode else ""
                text = f"Reproducir el sonido «{name}»" if name else "Reproducir un sonido"
                return text + (" en bucle" if n == 4 and self.value_of(a) == "0" else "")
        if (t, n) == (-4, 1):
            return f"Lanzar el evento «{self.text_of(a)}» a los {self.time_of(a)}"
        if (t, n) == (-5, 0):
            p = self.param(a, 9)  # posición (20 bytes) y después la instancia y el objeto
            if p and len(p.data) >= 24:
                return f"Crear «{self.obj_name(struct.unpack_from('<H', p.data, 22)[0])}»"
            return "Crear un objeto"
        return None

    def object_label(self, a: ev.Item) -> str | None:
        t, n = a.type, a.num
        ext = self.extension(a.obj)
        if t == 7:
            if n in COUNTER_ACTIONS:
                return f"{COUNTER_ACTIONS[n]} {self.value_of(a)}"
            if n in (83, 84):
                return f"Poner el {'mínimo' if n == 83 else 'máximo'} en {self.value_of(a)}"
        if t == 3:
            if n == 88 and self.literals(a):
                return "Cambiar el texto a «" + self.literals(a)[0] + "»"
            if n == 84:
                return f"Mostrar el párrafo {self.number(a, 31) + 1}"
            p = self.param(a, ev.P_COLOR)
            if n == 83 and p and len(p.data) >= 3:
                return f"Poner el color RGB({p.data[0]},{p.data[1]},{p.data[2]})"
        if ext == "kcwctrl":
            window = {80: "la posición horizontal", 81: "la posición vertical", 83: "el ancho", 84: "el alto"}
            if n in window:
                return f"Poner {window[n]} de la ventana en {self.value_of(a)}"
            if n == 98:
                return f"Poner el título «{self.text_of(a)}»"
        if ext == "kcpop" and n == 80 and self.literals(a):
            return "Mostrar el mensaje «" + self.literals(a)[0] + "»"
        if ext == "openurls" and n == 80 and self.literals(a):
            return "Abrir la dirección " + self.literals(a)[0]
        if ext == "get" and n == 80:
            return f"Descargar la dirección {self.text_of(a)}"
        if ext == "parser":
            if n == 80:
                return f"Poner el texto a analizar: {self.text_of(a)}"
            if n == 85:
                return "Quitar los delimitadores"
            if n == 87:
                return f"Poner el delimitador «{self.text_of(a)}» en {self.value_of(a)}"
        if t < 2 or n >= 80:
            return None
        # acciones que tienen todos los objetos
        simple = {1: "Poner en una posición", 4: "Detener", 5: "Arrancar", 15: "Detener la animación",
                  24: "Destruir", 26: "Ocultar", 27: "Mostrar", 29: "Lanzar un objeto"}
        if n in simple:
            return simple[n]
        if n == 2:
            return f"Poner la posición X en {self.value_of(a)}"
        if n == 6:
            return f"Poner la velocidad en {self.value_of(a)}"
        if n == 31:
            return f"Poner el valor {letter(self.number(a, 50))} en {self.value_of(a)}"
        if n == 32:
            return f"Sumar {self.value_of(a)} al valor {letter(self.number(a, 50))}"
        if n in (35, 36):
            return f"{'Encender' if n == 35 else 'Apagar'} la bandera {self.value_of(a)}"
        if n == 39:
            return f"Poner la semitransparencia en {self.value_of(a)}"
        if n == 40:
            return f"Forzar el cuadro de animación {self.value_of(a)}"
        if n == 49:
            return f"Poner el texto {letter(self.number(a, 61))} en {self.text_of(a)}"
        if n == 76:
            return f"Empezar un bucle por cada uno: «{self.text_of(a)}»"
        return None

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
