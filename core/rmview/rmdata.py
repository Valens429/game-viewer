"""RPG Maker MV/MZ → modelo de sentencias (`model.py`).

Un juego de RPG Maker no tiene un guion lineal: tiene mapas con eventos, y cada evento
tiene páginas con condiciones y una lista de comandos. Para reaprovechar el análisis
(grafo, decisiones, variables, finales, simulación de rutas) se traduce todo a las
mismas sentencias que produce un guion:

- `start` (en System.json) salta al mapa inicial.
- Cada mapa es una label "central" (`map001`). Primero corren los eventos automáticos
  (`if condición: jump página`) y después hay un menú de tipo `map` con una opción por cada
  página de evento que el jugador puede activar (hablar, tocar, procesos paralelos),
  con la condición que hace que esa página sea la activa.
- Cada página de evento es una label (`map001_ev2_p1`) que al terminar vuelve a su mapa.
  "Transferir jugador" salta a la label del otro mapa.
- Los eventos comunes son labels que se llaman (`call common001`) y vuelven.
- Las batallas llaman a la label de la tropa (sus páginas tienen diálogos).
- Interruptores, variables, interruptores locales, ítems, oro y grupo pasan a ser variables
  (`s3_puerta_abierta`, `v1_amistad`, `ss_m1_e3_A`, `item2_llave_vieja`, `oro`…) con código
  Python que el analizador y el simulador ya entienden. Nada de esto se ejecuta.
- Game Over y "volver al título" terminan el juego.

Los números de línea son correlativos dentro de cada archivo (RPG Maker no tiene líneas):
sirven para identificar cada comando, no para buscarlo en el JSON.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from . import model as m
from . import rgss

ENDS_GAME = "renpy.full_restart()"  # lo reconocen el analizador y el simulador como fin de juego
TRIGGERS = {0: "acción", 1: "al tocar", 2: "al tocar (evento)", 3: "automático", 4: "paralelo"}
_ASCII = re.compile(r"[^a-z0-9]+")
_ESC_CODE = re.compile(r"\\([A-Za-z]+)\[([^\]]*)\]")
_ESC_PLAIN = re.compile(r"\\[{}.|!><^$]")
_JS_SET = re.compile(r"\$game(Switches|Variables)\.setValue\(\s*(\d+)\s*,\s*([^;]+?)\s*\)\s*;?\s*$")
# Ruby (XP/VX/VX Ace): $game_switches[3] = true, $game_variables[2] += 1, $game_self_switches[[1, 3, "A"]] = true
_RB_SET = re.compile(r"\$game_(switches|variables)\[\s*(\d+)\s*\]\s*(=|\+=|-=)\s*(.+?)\s*;?\s*$")
_RB_SELF = re.compile(r"\$game_self_switches\[\s*\[\s*(\d+|@map_id|\$game_map\.map_id)\s*,\s*(\d+|@event_id)\s*,"
                      r"\s*['\"]([ABCD])['\"]\s*\]\s*\]\s*=\s*(true|false)\s*;?\s*$")
_JS_SELF = re.compile(r"\$gameSelfSwitches\.setValue\(\s*\[\s*(\d+|this\._mapId)\s*,\s*(\d+|this\._eventId)\s*,"
                      r"\s*['\"]([ABCD])['\"]\s*\]\s*,\s*(true|false)\s*\)\s*;?\s*$")
# scripts de mensajes populares de XP/VX: \name[Bob] (AMS), \nm[Bob] (UMS), \nb[Bob]
_NAME_TAG = re.compile(r"\\(?:name|nm|nb)\[([^\]]{1,30})\]", re.I)
# rostro al principio del mensaje (OneShot / ModShot): "@niko_upset Hola" → habla Niko
_FACE_TAG = re.compile(r"^@([A-Za-z][A-Za-z0-9]*)(?:_\w*)?\s+")
_NAME_COLOR = re.compile(r"^\\[Cc]\[\d+\](.{1,24}?)\\[Cc]\[0\]\s*[:：]?\s*$")
_NAME_BRACKET = re.compile(r"^[【\[](.{1,24})[】\]]\s*$")
_NAME_COLON = re.compile(r"^([^\s:：]{1,20}(?: [^\s:：]{1,20})?)\s*[:：]\s*$")
MAX_NAME = 24


def slug(text: str) -> str:
    """Parte de identificador legible a partir de un nombre ("Puerta abierta" → "puerta_abierta")."""
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return _ASCII.sub("_", t).strip("_")[:MAX_NAME].strip("_")


def _ident(prefix: str, num: int, name: str) -> str:
    s = slug(name)
    return f"{prefix}{num}_{s}" if s else f"{prefix}{num}"


@dataclass
class Ctx:
    """Dónde se está convirtiendo: sirve para interruptores locales, etiquetas y salidas."""

    file: str
    base: str  # prefijo para labels internas (bucles, etiquetas)
    exit: str | None  # label a la que vuelve al terminar (None = return)
    map_id: int | None = None
    ev_id: int | None = None
    where: str = ""
    loop_end: list[str] = field(default_factory=list)
    local_labels: dict[str, str] = field(default_factory=dict)
    loops: int = 0
    kind: str = "page"  # page | common | troop | map | start
    hidden_pics: dict = field(default_factory=dict)  # imágenes mostradas con opacidad 0 (aparecen al moverlas)


class Converter:
    def __init__(self, src) -> None:
        self.src = src
        self.warnings: list[dict] = []
        self.files: list[dict] = []
        self._line: dict[str, int] = {}
        self.vars: dict[str, tuple[str, str]] = {}  # nombre → (valor inicial, nombre original)
        self.scripts = 0
        self.plugin_cmds = 0
        self.unknown_codes: dict[int, int] = {}
        self._lower = {f.lower(): f for f in src.files()}
        # formato de los datos: .json (MV/MZ) o Marshal de Ruby (XP .rxdata, VX .rvdata, VX Ace .rvdata2)
        self.ext = ".json"
        self.rgss: str | None = None
        if "data/system.json" not in self._lower:
            for ext, ver in rgss.DATA_EXT.items():
                if "data/system" + ext in self._lower:
                    self.ext, self.rgss = ext, ver
                    break
        self.system: dict = self.load("System") or {}
        self.actors = self.load("Actors") or []
        self.items = self.load("Items") or []
        self.weapons = self.load("Weapons") or []
        self.armors = self.load("Armors") or []
        self.troops = self.load("Troops") or []
        self.commons = self.load("CommonEvents") or []
        self.map_infos = self.load("MapInfos") or []
        self.party = set(self.system.get("partyMembers") or [])
        self.currency = self.system.get("currencyUnit") or ""
        self.faces = {}
        for a in self.actors:
            if a and a.get("faceName"):
                self.faces.setdefault((a["faceName"], a.get("faceIndex", 0)), a["id"])
        self.actor_ids = {a["name"]: a["id"] for a in self.actors if a and a.get("name")}
        self.map_names: dict[int, str] = {}
        for mi in self.map_infos:
            if mi:
                self.map_names[mi["id"]] = mi.get("name") or f"Mapa {mi['id']}"
        self.common_names = {c["id"]: c.get("name") or "" for c in self.commons if c}
        self.troop_names = {t["id"]: t.get("name") or "" for t in self.troops if t}
        # eventos comunes automáticos / paralelos que arrancan al encender un interruptor
        self.switch_commons: dict[int, list[int]] = {}
        for c in self.commons:
            if c and c.get("trigger") in (1, 2) and c.get("list") and c.get("switchId"):
                self.switch_commons.setdefault(c["switchId"], []).append(c["id"])
        self.common_var_transfer = self._common_var_transfers()

    def _common_var_transfers(self) -> dict[int, int]:
        """Eventos comunes que hacen "Transferir jugador" con el mapa en una variable → id de esa variable.

        Patrón muy común (sobre todo en XP): la página guarda el mapa destino en una variable y llama
        a un evento común de transición. Si se sabe qué valor se guardó antes de la llamada, el salto
        se resuelve en la página. Incluye eventos comunes que llaman a otro que transfiere.
        """
        direct: dict[int, int] = {}
        calls: dict[int, set[int]] = {}
        for c in self.commons:
            if not c:
                continue
            for cmd in c.get("list") or []:
                code, p = (cmd or {}).get("code"), (cmd or {}).get("parameters") or []
                if code == 201 and p and p[0] == 1 and len(p) > 1:
                    direct.setdefault(c["id"], p[1])
                elif code == 117 and p:
                    calls.setdefault(c["id"], set()).add(p[0])
                elif code == 121 and len(p) > 2 and p[2] == 0:  # encender un interruptor arranca otros
                    for sw in range(p[0], p[1] + 1):
                        calls.setdefault(c["id"], set()).update(self.switch_commons.get(sw, []))
        changed = True
        while changed:
            changed = False
            for cid, targets in calls.items():
                if cid in direct:
                    continue
                for t in targets:
                    if t in direct:
                        direct[cid] = direct[t]
                        changed = True
                        break
        return direct

    # ------------------------------------------------------------- lectura
    def path(self, name: str) -> str:
        """Archivo de datos ("Map001" → "data/Map001.json" o "Data/Map001.rxdata", como esté escrito)."""
        rel = f"data/{name}{self.ext}"
        return self._lower.get(rel.lower(), rel if self.ext == ".json" else f"Data/{name}{self.ext}")

    def load(self, name: str) -> Any:
        rel = self.path(name)
        if rel.lower() not in self._lower:
            return None
        try:
            if not self.rgss:
                text, _ = self.src.read_text(rel)
                return json.loads(text)
            data = rgss.plain(rgss.loads(self.src.read_bytes(rel)))
        except (OSError, ValueError, rgss.MarshalError) as exc:
            self.warn(f"No se pudo leer {rel}: {exc}", "error", rel)
            return None
        ver = self.rgss
        if name == "System":
            return rgss.system_to_mv(data if isinstance(data, dict) else {}, self.ini_title())
        if name.startswith("Map") and name[3:].isdigit():
            return rgss.map_to_mv(data, ver) if isinstance(data, dict) else None
        if name == "CommonEvents":
            return rgss.common_to_mv(rgss.table_to_mv(data), ver)
        if name == "Troops":
            return rgss.troops_to_mv(rgss.table_to_mv(data), ver)
        return rgss.table_to_mv(data)

    def ini_rtp(self) -> str | None:
        """XP: RTP1–RTP3; VX y VX Ace: RTP (el paquete de gráficos estándar que el juego usa)."""
        rel = self._lower.get("game.ini")
        if not rel:
            return None
        try:
            text = self.src.read_bytes(rel).decode("utf-8", "replace")
        except OSError:
            return None
        names = re.findall(r"^\s*RTP\d?\s*=\s*(\S.*?)\s*$", text, re.M | re.I)
        return ", ".join(names) or None

    def ini_title(self) -> str | None:
        rel = self._lower.get("game.ini")
        if not rel:
            return None
        try:
            return rgss.ini_title(self.src.read_bytes(rel).decode("utf-8", "replace"))
        except OSError:
            return None

    def warn(self, message: str, level: str = "warning", file: str | None = None, line: int | None = None) -> None:
        self.warnings.append({"level": level, "message": message, "file": file, "line": line})

    def ln(self, file: str) -> int:
        self._line[file] = self._line.get(file, 0) + 1
        return self._line[file]

    # ------------------------------------------------------------- nombres
    @property
    def version(self) -> str:
        if self.rgss:
            return self.rgss
        files = set(self.src.files())
        if "advanced" in self.system or "js/rmmz_core.js" in files:
            return "MZ"
        return "MV"

    def _named(self, table: list, i: int) -> str:
        if 0 < i < len(table) and isinstance(table[i], str):
            return table[i]
        if 0 < i < len(table) and isinstance(table[i], dict):
            return table[i].get("name") or ""
        return ""

    def sw(self, i: int) -> str:
        name = self._named(self.system.get("switches") or [], i)
        ident = _ident("s", i, name)
        self.vars.setdefault(ident, ("False", f"Interruptor {i:04d}" + (f": {name}" if name else "")))
        return ident

    def var(self, i: int) -> str:
        name = self._named(self.system.get("variables") or [], i)
        ident = _ident("v", i, name)
        self.vars.setdefault(ident, ("0", f"Variable {i:04d}" + (f": {name}" if name else "")))
        return ident

    def self_sw(self, ctx: Ctx, ch: str) -> str | None:
        if ctx.map_id is None or ctx.ev_id is None:
            return None
        ident = f"ss_m{ctx.map_id}_e{ctx.ev_id}_{ch}"
        self.vars.setdefault(ident, ("False", f"Interruptor local {ch} · {ctx.where}"))
        return ident

    def item(self, kind: str, i: int) -> str:
        table, prefix, label = {
            "item": (self.items, "item", "Ítem"),
            "weapon": (self.weapons, "arma", "Arma"),
            "armor": (self.armors, "armadura", "Armadura"),
        }[kind]
        name = self._named(table, i)
        ident = _ident(prefix, i, name)
        self.vars.setdefault(ident, ("0", f"{label} {i:04d}" + (f": {name}" if name else "")))
        return ident

    def inventory(self) -> dict:
        """Todo lo que puede llevar el grupo (base de datos): ítems, armas y armaduras con nombre, más el oro.

        Cada uno apunta a la variable del análisis que lo cuenta (`item3_pocion`, `arma2_espada`, `oro`…): al jugar,
        cambiar la cantidad cambia esa variable. Las que el guion nunca usa también se pueden tener.
        """
        out: dict = {"gold": {"var": "oro", "currency": self.currency or None}}
        for key, kind, table in (("items", "item", self.items), ("weapons", "weapon", self.weapons), ("armors", "armor", self.armors)):
            rows = []
            for i, e in enumerate(table):
                if i == 0 or not isinstance(e, dict) or not (e.get("name") or "").strip():
                    continue
                prefix = {"item": "item", "weapon": "arma", "armor": "armadura"}[kind]
                rows.append({"id": i, "name": e["name"], "var": _ident(prefix, i, e["name"]),
                             "icon": e.get("iconIndex") or None, "key": bool(kind == "item" and e.get("itypeId") == 2)})
            out[key] = rows
        return out

    def gold(self) -> str:
        self.vars.setdefault("oro", ("0", "Oro" + (f" ({self.currency})" if self.currency else "")))
        return "oro"

    def in_party(self, actor_id: int) -> str:
        name = self.actor_name(actor_id)
        ident = _ident("grupo", actor_id, name)
        self.vars.setdefault(ident, ("True" if actor_id in self.party else "False",
                                     f"En el grupo: {name or f'actor {actor_id}'}"))
        return ident

    def actor_name(self, i: int) -> str:
        return self._named(self.actors, i)

    @staticmethod
    def map_label(map_id: int) -> str:
        return f"map{map_id:03d}"

    @staticmethod
    def common_label(cid: int) -> str:
        return f"common{cid:03d}"

    @staticmethod
    def troop_label(tid: int) -> str:
        return f"troop{tid:03d}"

    # --------------------------------------------------------------- texto
    def text(self, raw: str) -> str:
        """Códigos de escape de RPG Maker → texto con interpolación al estilo del visor."""
        raw = (raw or "").replace("\\\\", "\x00")

        def code(mt: re.Match) -> str:
            c, arg = mt.group(1).upper(), mt.group(2)
            num = int(arg) if arg.isdigit() else None
            if c == "V" and num is not None:
                return f"\x01{self.var(num)}\x02"
            if c == "N" and num is not None:
                return self.actor_name(num) or f"(actor {num})"
            if c == "P" and num is not None:
                return f"(integrante {num} del grupo)"
            return ""  # \C[n] color, \I[n] ícono, \FS[n], \PX[n]…

        raw = _ESC_CODE.sub(code, raw)
        raw = _ESC_PLAIN.sub("", raw)
        raw = re.sub(r"\\G(?![A-Za-z])", self.currency, raw, flags=re.I)
        # códigos sueltos sin argumento que quedan (\p pausa de ModShot, \w, \s…)
        raw = re.sub(r"\\[A-Za-z]{1,2}(?![A-Za-z\[])", "", raw)
        # corchetes y llaves literales van dobles; [variable] es interpolación
        raw = raw.replace("[", "[[").replace("{", "{{").replace("\x01", "[").replace("\x02", "]")
        return raw.replace("\x00", "\\")

    def speaker(self, params: list, lines: list[str]) -> tuple[str | None, bool, list[str]]:
        """(quién, es_nombre_literal, líneas sin el nombre)."""
        face = params[0] if params else ""
        idx = params[1] if len(params) > 1 else 0
        name = params[4] if len(params) > 4 and isinstance(params[4], str) else ""
        if not name:
            for k, ln in enumerate(lines):
                mt = _NAME_TAG.search(ln)
                if mt:
                    name = mt.group(1)
                    rest = (ln[:mt.start()] + ln[mt.end():]).strip()
                    lines = lines[:k] + ([rest] if rest else []) + lines[k + 1:]
                    break
        if not name and lines:
            mt = _FACE_TAG.match(lines[0])
            if mt:
                name = mt.group(1).capitalize()
                base = re.sub(r"\d+[a-z]?$", "", name)  # niko2 / proto2b: otro set de rostros del mismo actor
                if base != name and base in self.actor_ids:
                    name = base
                lines = [lines[0][mt.end():]] + lines[1:]
        if not name and len(lines) > 1:
            first = lines[0].strip()
            for rx in (_NAME_COLOR, _NAME_BRACKET, _NAME_COLON):
                mt = rx.match(first)
                if mt:
                    name, lines = mt.group(1), lines[1:]
                    break
        if name:
            name = self.text(name).replace("[[", "[").replace("{{", "{").strip()
            aid = self.actor_ids.get(name)
            if aid:
                return f"actor{aid}", False, lines
            return name, True, lines
        if face:
            aid = self.faces.get((face, idx))
            if aid:
                return f"actor{aid}", False, lines
        return None, False, lines

    def face(self, params: list, lines: list[str]) -> str | None:
        """Rostro del mensaje: el de MV/MZ (hoja + índice) o el "@rostro" al principio (OneShot)."""
        name, idx = (params[0] if params and isinstance(params[0], str) else ""), 0
        if name:
            idx = params[1] if len(params) > 1 and isinstance(params[1], int) else 0
        elif lines:
            mt = _FACE_TAG.match(lines[0])
            if mt:
                name = lines[0][1:mt.end()].strip()
        if not name:
            return None
        base = ("graphics/faces/" if self.rgss else "img/faces/") + name.lower()
        for ext in (".png", ".jpg", ".bmp", ".webp"):
            f = self._lower.get(base + ext)
            if f:
                return f if self.rgss == "XP" else f"{f}#{idx}"  # XP: imagen suelta; VX, VX Ace, MV y MZ: hoja de 4×2 rostros
        return None

    # --------------------------------------------------------- condiciones
    def condition(self, p: list, ctx: Ctx) -> str:
        """Parámetros de "Condicional" (111) → expresión Python."""
        kind = p[0] if p else -1
        try:
            if kind == 0:
                return self.sw(p[1]) if p[2] == 0 else f"not {self.sw(p[1])}"
            if kind == 1:
                left = self.var(p[1])
                right = str(p[3]) if p[2] == 0 else self.var(p[3])
                op = ["==", ">=", "<=", ">", "<", "!="][p[4]]
                return f"{left} {op} {right}"
            if kind == 2:
                ss = self.self_sw(ctx, p[1])
                if ss:
                    return ss if p[2] == 0 else f"not {ss}"
                return f"_interruptor_local_{p[1]}"
            if kind == 4:
                if p[2] == 0:
                    return self.in_party(p[1])
                return f"_actor_{p[1]}"
            if kind == 7:
                op = [">=", "<=", "<"][p[2]]
                return f"{self.gold()} {op} {p[1]}"
            if kind in (8, 9, 10):
                ident = self.item({8: "item", 9: "weapon", 10: "armor"}[kind], p[1])
                return f"{ident} > 0"
            if kind == 12:
                return f"_script({json.dumps(str(p[1]), ensure_ascii=False)})"
        except (IndexError, TypeError):
            pass
        names = {3: "_temporizador", 5: "_enemigo", 6: "_direccion", 11: "_boton", 13: "_vehiculo"}
        return names.get(kind, "_condicion")

    def page_condition(self, c: dict, ctx: Ctx) -> list[str]:
        parts = []
        if c.get("switch1Valid"):
            parts.append(self.sw(c["switch1Id"]))
        if c.get("switch2Valid"):
            parts.append(self.sw(c["switch2Id"]))
        if c.get("variableValid"):
            parts.append(f"{self.var(c['variableId'])} >= {c.get('variableValue', 0)}")
        if c.get("selfSwitchValid"):
            ss = self.self_sw(ctx, c.get("selfSwitchCh", "A"))
            if ss:
                parts.append(ss)
        if c.get("itemValid"):
            parts.append(f"{self.item('item', c['itemId'])} > 0")
        if c.get("actorValid"):
            parts.append(self.in_party(c["actorId"]))
        return parts

    # ------------------------------------------------------------ comandos
    def stmt(self, cls, ctx: Ctx, **kw):
        return cls(file=ctx.file, line=self.ln(ctx.file), **kw)

    def exit_stmt(self, ctx: Ctx) -> m.Stmt:
        if ctx.exit:
            return self.stmt(m.Jump, ctx, target=ctx.exit)
        return self.stmt(m.Return, ctx)

    def py(self, ctx: Ctx, code: str) -> m.Python:
        return self.stmt(m.Python, ctx, code=code)

    def block(self, cmds: list[dict], i: int, indent: int, ctx: Ctx,
              known: dict[int, frozenset] | None = None) -> tuple[list[m.Stmt], int]:
        """Convierte los comandos con sangría `indent` desde `i`.

        `known`: variables cuyo valor en este punto es uno de unos pocos números conocidos (para resolver
        "Transferir jugador" según variables). Se actualiza en el lugar: al volver, refleja el final del bloque.
        """
        if known is None:
            known = {}
        out: list[m.Stmt] = []
        transfer: m.Stmt | None = None  # "Transferir jugador" se hace al final del bloque
        n = len(cmds)
        while i < n:
            c = cmds[i] or {}
            code, ind, p = c.get("code", 0), c.get("indent", 0), c.get("parameters") or []
            if ind < indent:
                break
            if code == 0:
                i += 1
                if ind == indent:
                    break
                continue
            if ind > indent:  # comando suelto con más sangría (no debería pasar)
                i += 1
                continue
            i += 1

            if code == 101:  # Mostrar texto
                lines = []
                while i < n and cmds[i].get("code") == 401:
                    lines.append(str((cmds[i].get("parameters") or [""])[0]))
                    i += 1
                face = self.face(p, lines)
                who, literal, lines = self.speaker(p, lines)
                text = self.text("\n".join(lines))
                if text.strip():
                    out.append(self.stmt(m.Say, ctx, who=who, text=text, who_literal=literal, face=face))
            elif code == 105:  # Texto desplazable
                lines = []
                while i < n and cmds[i].get("code") == 405:
                    lines.append(str((cmds[i].get("parameters") or [""])[0]))
                    i += 1
                text = self.text("\n".join(lines))
                if text.strip():
                    out.append(self.stmt(m.Say, ctx, who=None, text=text))
            elif code == 102:  # Mostrar opciones
                menu = self.stmt(m.Menu, ctx)
                options = p[0] if p and isinstance(p[0], list) else []
                states = [dict(known)]
                while i < n and cmds[i].get("indent") == ind and cmds[i].get("code") in (402, 403):
                    cc = cmds[i]
                    cp = cc.get("parameters") or []
                    if cc["code"] == 402:
                        raw = cp[1] if len(cp) > 1 else (options[cp[0]] if cp and cp[0] < len(options) else "")
                        text = self.text(str(raw))
                    else:
                        text = "(Cancelar)"
                    line = self.ln(ctx.file)
                    states.append(dict(known))
                    body, i = self.block(cmds, i + 1, ind + 1, ctx, states[-1])
                    menu.choices.append(m.MenuChoice(line=line, text=text, block=body))
                _merge_known(known, states)
                if i < n and cmds[i].get("code") == 404 and cmds[i].get("indent") == ind:
                    i += 1
                if out and isinstance(out[-1], m.Say):  # el mensaje anterior se ve junto a las opciones
                    menu.captions.append(out.pop())
                out.append(menu)
            elif code == 103:  # Ingresar número
                out.append(self.py(ctx, f"{self.var(p[0])} = _numero_ingresado"))
            elif code == 104:  # Seleccionar ítem
                out.append(self.py(ctx, f"{self.var(p[0])} = _item_elegido"))
            elif code == 111:  # Condicional
                st = self.stmt(m.If, ctx)
                cond = self.condition(p, ctx)
                states = [dict(known), dict(known)]
                body, i = self.block(cmds, i, ind + 1, ctx, states[0])
                st.entries.append(m.IfEntry(line=st.line, condition=cond, block=body))
                if i < n and cmds[i].get("code") == 411 and cmds[i].get("indent") == ind:
                    line = self.ln(ctx.file)
                    body, i = self.block(cmds, i + 1, ind + 1, ctx, states[1])
                    st.entries.append(m.IfEntry(line=line, condition=None, block=body))
                _merge_known(known, states)
                if i < n and cmds[i].get("code") == 412 and cmds[i].get("indent") == ind:
                    i += 1
                out.append(st)
            elif code == 112:  # Bucle
                ctx.loops += 1
                start = f"{ctx.base}_bucle{ctx.loops}"
                end = f"{start}_fin"
                ctx.loop_end.append(end)
                head = self.stmt(m.Label, ctx, name=start, title="bucle", kind="loop")
                states = [dict(known), dict(known)]
                body, i = self.block(cmds, i, ind + 1, ctx, states[1])
                _merge_known(known, states)
                ctx.loop_end.pop()
                if i < n and cmds[i].get("code") == 413 and cmds[i].get("indent") == ind:
                    i += 1
                out += [head, *body, self.stmt(m.Jump, ctx, target=start),
                        self.stmt(m.Label, ctx, name=end, title="fin del bucle", kind="loop")]
            elif code == 113:  # Salir del bucle
                if ctx.loop_end:
                    out.append(self.stmt(m.Jump, ctx, target=ctx.loop_end[-1]))
            elif code == 115:  # Salir del evento
                out.append(self.exit_stmt(ctx))
            elif code == 117:  # Evento común
                cid = p[0] if p else 0
                if cid in self.common_names:
                    out.append(self.stmt(m.Call, ctx, target=self.common_label(cid)))
                    transfer = self.common_transfer_at(cid, known, ctx) or transfer
                else:
                    self.warn(f"Llamada a un evento común que no existe: {cid}", "warning", ctx.file)
            elif code == 118:  # Etiqueta (si se repite en la página, el juego salta siempre a la primera)
                name = str(p[0] if p else "")
                if _first_label(cmds, name) == i - 1:
                    out.append(self.stmt(m.Label, ctx, name=self.local_label(ctx, name),
                                         title=f"etiqueta {name}", kind="local"))
            elif code == 119:  # Saltar a etiqueta: sin una etiqueta con ese nombre exacto en la página, no hace nada
                name = str(p[0] if p else "")
                if _first_label(cmds, name) is not None:
                    out.append(self.stmt(m.Jump, ctx, target=self.local_label(ctx, name)))
            elif code == 121:  # Interruptores
                val = "True" if p[2] == 0 else "False"
                out.append(self.py(ctx, "\n".join(f"{self.sw(k)} = {val}" for k in range(p[0], p[1] + 1))))
                if p[2] == 0:  # los eventos comunes automáticos/paralelos de ese interruptor arrancan ahora
                    for k in range(p[0], p[1] + 1):
                        for cid in self.switch_commons.get(k, []):
                            if ctx.kind == "common" and self._cid(ctx) == cid:
                                continue
                            out.append(self.stmt(m.Call, ctx, target=self.common_label(cid)))
                            transfer = self.common_transfer_at(cid, known, ctx) or transfer
            elif code == 122:  # Variables
                for k in range(p[0], p[1] + 1) if len(p) > 1 else []:
                    if len(p) > 4 and p[2] == 0 and p[3] == 0 and isinstance(p[4], int):
                        known[k] = frozenset({p[4]})
                    else:
                        known.pop(k, None)
                st = self.control_variables(p, ctx)
                if st:
                    out.append(st)
            elif code == 123:  # Interruptor local
                ss = self.self_sw(ctx, p[0])
                if ss:
                    out.append(self.py(ctx, f"{ss} = {'True' if p[1] == 0 else 'False'}"))
            elif code == 125:  # Oro
                out.append(self.py(ctx, f"{self.gold()} {'+=' if p[0] == 0 else '-='} {self.operand(p[1], p[2])}"))
            elif code in (126, 127, 128):  # Ítems, armas, armaduras
                ident = self.item({126: "item", 127: "weapon", 128: "armor"}[code], p[0])
                out.append(self.py(ctx, f"{ident} {'+=' if p[1] == 0 else '-='} {self.operand(p[2], p[3])}"))
            elif code == 129:  # Grupo
                out.append(self.py(ctx, f"{self.in_party(p[0])} = {'True' if p[1] == 0 else 'False'}"))
            elif code == 201:  # Transferir jugador
                if p and p[0] == 0:
                    target = self.map_label(p[1])
                    transfer = self.stmt(m.Jump, ctx, target=target)
                elif len(p) > 1:
                    if ctx.kind == "common" and self.common_var_transfer.get(self._cid(ctx)) == p[1]:
                        pass  # lo resuelve quien llama a este evento común
                    else:
                        transfer = self.var_transfer(p[1], known, ctx)
            elif code == 231:  # Mostrar imagen (con opacidad 0 no se ve hasta que "Mover imagen" la sube)
                if len(p) > 8 and p[8] == 0:
                    ctx.hidden_pics[p[0]] = str(p[1])
                    out.append(self.stmt(m.ShowImage, ctx, action="hide", image=f"pic{p[0]}"))
                else:
                    ctx.hidden_pics.pop(p[0], None)
                    out.append(self.stmt(m.ShowImage, ctx, action="show", image=str(p[1]), tag=f"pic{p[0]}"))
            elif code == 232:  # Mover imagen: lo que importa acá es si termina visible o transparente
                if len(p) > 8 and isinstance(p[8], int):
                    if p[8] == 0:
                        out.append(self.stmt(m.ShowImage, ctx, action="hide", image=f"pic{p[0]}"))
                    elif p[0] in ctx.hidden_pics:
                        out.append(self.stmt(m.ShowImage, ctx, action="show", image=ctx.hidden_pics.pop(p[0]),
                                             tag=f"pic{p[0]}"))
            elif code == 235:  # Borrar imagen
                out.append(self.stmt(m.ShowImage, ctx, action="hide", image=f"pic{p[0]}"))
            elif code in (241, 245, 249, 250):  # BGM, BGS, ME, SE
                audio = p[0] if p and isinstance(p[0], dict) else {}
                name = audio.get("name") or ""
                folder, channel = {241: ("bgm", "music"), 245: ("bgs", "ambient"),
                                   249: ("me", "sound"), 250: ("se", "sound")}[code]
                if name:
                    out.append(self.stmt(m.Audio, ctx, action="play", channel=channel,
                                         sound=json.dumps(f"{folder}/{name}", ensure_ascii=False)))
                elif code in (241, 245):
                    out.append(self.stmt(m.Audio, ctx, action="stop", channel=channel))
            elif code in (242, 246):  # Fundir BGM / BGS
                out.append(self.stmt(m.Audio, ctx, action="stop", channel="music" if code == 242 else "ambient"))
            elif code == 251:  # Detener SE
                out.append(self.stmt(m.Audio, ctx, action="stop", channel="sound"))
            elif code == 261:  # Película
                out.append(self.stmt(m.Other, ctx, keyword="movie", text=f"Video: {p[0] if p else ''}"))
            elif code == 284:  # Fondo (parallax)
                if p and p[0]:
                    out.append(self.stmt(m.ShowImage, ctx, action="scene", image=f"parallax {p[0]}"))
            elif code == 301:  # Batalla
                out += self.battle(cmds, p, ind, ctx)
                states = [dict(known)]
                while i < n and cmds[i].get("indent") == ind and cmds[i].get("code") in (601, 602, 603):
                    cc = cmds[i]
                    cond = {601: "victoria", 602: "huida", 603: "derrota"}[cc["code"]]
                    line = self.ln(ctx.file)
                    states.append(dict(known))
                    body, i = self.block(cmds, i + 1, ind + 1, ctx, states[-1])
                    if not isinstance(out[-1], m.If):
                        out.append(self.stmt(m.If, ctx))
                    out[-1].entries.append(m.IfEntry(line=line, condition=f'_resultado_batalla == "{cond}"',
                                                     block=body))
                _merge_known(known, states)
                if i < n and cmds[i].get("code") == 604 and cmds[i].get("indent") == ind:
                    i += 1
            elif code == 302:  # Tienda
                out.append(self.stmt(m.Other, ctx, keyword="shop", text="Tienda"))
            elif code == 303:  # Ingresar nombre
                out.append(self.stmt(m.Other, ctx, keyword="name", text=f"Nombre de {self.actor_name(p[0])}"))
            elif code == 353:  # Game Over
                out.append(self.py(ctx, f"{ENDS_GAME}  # Game Over"))
            elif code == 354:  # Volver a la pantalla de título
                out.append(self.py(ctx, f"{ENDS_GAME}  # Volver al título"))
            elif code == 355:  # Script
                lines = [str(p[0] if p else "")]
                while i < n and cmds[i].get("code") == 655:
                    lines.append(str((cmds[i].get("parameters") or [""])[0]))
                    i += 1
                out += self.script(lines, ctx)
            elif code in (356, 357):  # Comando de plugin (MV / MZ)
                self.plugin_cmds += 1
                text = " ".join(str(x) for x in p[:3] if isinstance(x, str) and x)
                out.append(self.stmt(m.Other, ctx, keyword="plugin", text=f"Plugin: {text}"))
                while i < n and cmds[i].get("code") == 657:
                    i += 1
            elif code == 108:  # Comentario
                lines = [str(p[0] if p else "")]
                while i < n and cmds[i].get("code") == 408:
                    lines.append(str((cmds[i].get("parameters") or [""])[0]))
                    i += 1
                out.append(self.stmt(m.Other, ctx, keyword="comment", text="// " + " / ".join(lines)))
            elif code in (401, 402, 403, 404, 405, 408, 411, 412, 413, 601, 602, 603, 604, 655, 657):
                pass  # partes de otros comandos que quedaron sueltas
            else:
                self.unknown_codes[code] = self.unknown_codes.get(code, 0) + 1
        if transfer is not None:
            out.append(transfer)
        return out, i

    @staticmethod
    def _cid(ctx: Ctx) -> int | None:
        return int(ctx.base[6:9]) if ctx.kind == "common" and ctx.base[6:9].isdigit() else None

    def common_transfer_at(self, cid: int, known: dict[int, frozenset], ctx: Ctx) -> m.Stmt | None:
        """Si el evento común `cid` cambia de mapa según una variable, el salto que corresponde acá."""
        var = self.common_var_transfer.get(cid)
        if var is None:
            return None
        if ctx.kind == "common" and self.common_var_transfer.get(self._cid(ctx)) == var and var not in known:
            return None  # lo resuelve quien llama a este evento común
        return self.var_transfer(var, known, ctx)

    def var_transfer(self, var: int, known: dict[int, frozenset], ctx: Ctx) -> m.Stmt:
        values = sorted(known.get(var, ()))
        if values and all(v in self.map_names for v in values):
            if len(values) == 1:
                return self.stmt(m.Jump, ctx, target=self.map_label(values[0]))
            st = self.stmt(m.If, ctx)  # el mapa depende de qué rama se tomó antes
            for k, v in enumerate(values):
                cond = None if k == len(values) - 1 else f"{self.var(var)} == {v}"
                st.entries.append(m.IfEntry(line=st.line, condition=cond,
                                            block=[self.stmt(m.Jump, ctx, target=self.map_label(v))]))
            return st
        return self.stmt(m.Jump, ctx, target=self.var(var), expression=True)

    def local_label(self, ctx: Ctx, name: str) -> str:
        if name not in ctx.local_labels:
            s = slug(name) or "etiqueta"
            ident = f"{ctx.base}_{s}"
            while ident in ctx.local_labels.values():
                ident += "_"
            ctx.local_labels[name] = ident
        return ctx.local_labels[name]

    def operand(self, kind: int, value) -> str:
        return self.var(value) if kind == 1 else str(value)

    def control_variables(self, p: list, ctx: Ctx) -> m.Stmt | None:
        try:
            start, end, op, kind = p[0], p[1], p[2], p[3]
        except (IndexError, TypeError):
            return None
        if kind == 0:
            value = str(p[4])
        elif kind == 1:
            value = self.var(p[4])
        elif kind == 2:
            value = f"renpy.random.randint({p[4]}, {p[5]})"
        elif kind == 3:
            value = self.game_data(p[4:])
        else:
            value = f"_script({json.dumps(str(p[4]) if len(p) > 4 else '', ensure_ascii=False)})"
        sym = ["=", "+=", "-=", "*=", "//=", "%="][op] if 0 <= op <= 5 else "="
        return self.py(ctx, "\n".join(f"{self.var(k)} {sym} {value}" for k in range(start, end + 1)))

    def game_data(self, d: list) -> str:
        kind = d[0] if d else -1
        try:
            if kind == 0:
                return self.item("item", d[1])
            if kind == 1:
                return self.item("weapon", d[1])
            if kind == 2:
                return self.item("armor", d[1])
            if kind == 7 and d[1] == 2:
                return self.gold()
        except (IndexError, TypeError):
            pass
        return "_dato_del_juego"

    def script(self, lines: list[str], ctx: Ctx) -> list[m.Stmt]:
        """Script (JavaScript en MV/MZ, Ruby en XP/VX): se entienden solo los cambios simples de
        interruptores y variables."""
        out = []
        rest = []
        for line in lines:
            ln = line.strip()
            mt = _RB_SET.match(ln)
            if mt:
                kind, num, op, val = mt.group(1), int(mt.group(2)), mt.group(3), mt.group(4)
                ident = self.sw(num) if kind == "switches" else self.var(num)
                py = {"true": "True", "false": "False"}.get(val, val if re.fullmatch(r"-?\d+", val) else "_script")
                if kind == "switches" and op != "=":
                    py, op = "_script", "="
                out.append(self.py(ctx, f"{ident} {op} {py}"))
                continue
            mt = _RB_SELF.match(ln)
            if mt and ctx.map_id is not None:
                mid = ctx.map_id if not mt.group(1).isdigit() else int(mt.group(1))
                eid = ctx.ev_id if not mt.group(2).isdigit() else int(mt.group(2))
                if mid == ctx.map_id and eid == ctx.ev_id:
                    ss = self.self_sw(ctx, mt.group(3))
                    out.append(self.py(ctx, f"{ss} = {'True' if mt.group(4) == 'true' else 'False'}"))
                    continue
            mt = _JS_SET.match(ln)
            if mt:
                kind, num, val = mt.group(1), int(mt.group(2)), mt.group(3)
                ident = self.sw(num) if kind == "Switches" else self.var(num)
                py = {"true": "True", "false": "False"}.get(val, val if re.fullmatch(r"-?\d+", val) else "_script")
                out.append(self.py(ctx, f"{ident} = {py}"))
                continue
            mt = _JS_SELF.match(ln)
            if mt and ctx.map_id is not None:
                mid = ctx.map_id if not mt.group(1).isdigit() else int(mt.group(1))
                eid = ctx.ev_id if not mt.group(2).isdigit() else int(mt.group(2))
                if mid == ctx.map_id and eid == ctx.ev_id:
                    ss = self.self_sw(ctx, mt.group(3))
                    out.append(self.py(ctx, f"{ss} = {'True' if mt.group(4) == 'true' else 'False'}"))
                    continue
            if ln:
                rest.append(ln)
        if rest:
            self.scripts += 1
            out.append(self.stmt(m.Other, ctx, keyword="script", text="Script: " + " ".join(rest)))
        return out

    def battle(self, cmds: list[dict], p: list, ind: int, ctx: Ctx) -> list[m.Stmt]:
        kind = p[0] if p else 0
        troop = p[1] if kind == 0 and len(p) > 1 else None
        if troop and troop in self.troop_names:
            return [self.stmt(m.Call, ctx, target=self.troop_label(troop))]
        what = "una tropa según una variable" if kind == 1 else "un encuentro aleatorio"
        return [self.stmt(m.Other, ctx, keyword="battle", text=f"Batalla contra {what}")]

    # ------------------------------------------------------------- páginas
    def page_body(self, cmds: list[dict], ctx: Ctx) -> list[m.Stmt]:
        body, _ = self.block(cmds or [], 0, 0, ctx)
        if not _ends(body):
            body.append(self.exit_stmt(ctx))
        return body

    def convert_map(self, map_id: int) -> None:
        rel = self.path(f"Map{map_id:03d}")
        data = self.load(f"Map{map_id:03d}")
        if not isinstance(data, dict):
            if rel.lower() not in self._lower:
                self.warn(f"Falta el archivo del mapa {map_id} ({self.map_names.get(map_id, '')})", "warning", rel)
            return
        name = self.map_names.get(map_id) or data.get("displayName") or f"Mapa {map_id}"
        hub_name = self.map_label(map_id)
        hub = m.Label(file=rel, line=self.ln(rel), name=hub_name, title=name, kind="map")
        hub_ctx = Ctx(file=rel, base=hub_name, exit=hub_name, map_id=map_id, where=name)
        stmts: list[m.Stmt] = [hub]
        if data.get("autoplayBgm") and (data.get("bgm") or {}).get("name"):
            hub.block.append(self.stmt(m.Audio, hub_ctx, action="play", channel="music",
                                       sound=json.dumps("bgm/" + data["bgm"]["name"], ensure_ascii=False)))
        if data.get("parallaxName"):
            hub.block.append(self.stmt(m.ShowImage, hub_ctx, action="scene", image=f"parallax {data['parallaxName']}"))
        for c in self.commons:  # eventos comunes automáticos: corren en cualquier mapa con su interruptor
            if c and c.get("trigger") == 1 and c.get("list"):
                st = self.stmt(m.If, hub_ctx)
                st.entries.append(m.IfEntry(line=st.line, condition=self.sw(c["switchId"]),
                                            block=[self.stmt(m.Call, hub_ctx, target=self.common_label(c["id"]))]))
                hub.block.append(st)

        auto = self.stmt(m.If, hub_ctx)
        menu = self.stmt(m.Menu, hub_ctx, kind="map")
        for ev in data.get("events") or []:
            if not ev:
                continue
            eid = ev["id"]
            ev_name = ev.get("name") or f"EV{eid:03d}"
            pages = ev.get("pages") or []
            ctx_ev = Ctx(file=rel, base="", exit=hub_name, map_id=map_id, ev_id=eid, where=f"{name} / {ev_name}")
            conds = [self.page_condition(pg.get("conditions") or {}, ctx_ev) for pg in pages]
            for pi, pg in enumerate(pages):
                cmds = pg.get("list") or []
                if not any((c or {}).get("code") not in (0, None) for c in cmds):
                    continue  # página vacía (decoración, o "apagada" con un interruptor local)
                later = conds[pi + 1:]
                if any(not lc for lc in later):
                    continue  # una página posterior sin condiciones siempre gana: esta nunca se activa
                parts = list(conds[pi]) + [f"not ({' and '.join(lc)})" if len(lc) > 1 else f"not {lc[0]}"
                                           for lc in later]
                cond = " and ".join(parts) or None
                label = f"{hub_name}_ev{eid}_p{pi + 1}"
                multi = sum(1 for pg2 in pages if any((c or {}).get("code") not in (0, None)
                                                      for c in pg2.get("list") or [])) > 1
                title = f"{ev_name} (página {pi + 1})" if multi else ev_name
                ctx = Ctx(file=rel, base=label, exit=hub_name, map_id=map_id, ev_id=eid,
                          where=f"{name} / {ev_name}")
                plabel = m.Label(file=rel, line=self.ln(rel), name=label, title=title, kind="page")
                plabel.block = self.page_body(cmds, ctx)
                stmts.append(plabel)
                trigger = pg.get("trigger", 0)
                if trigger == 3:
                    auto.entries.append(m.IfEntry(line=self.ln(rel), condition=cond or "True",
                                                  block=[self.stmt(m.Jump, hub_ctx, target=label)]))
                else:
                    text = title if trigger in (0,) else f"{title} ({TRIGGERS.get(trigger, '')})"
                    how = TRIGGERS.get(trigger, "").split(" (")[0].capitalize() or "Acción"
                    ref = {"room": hub_name, "mapId": map_id, "object": ev_name, "event": f"page{pi + 1}",
                           "trigger": {0: "action", 1: "collision", 2: "collision", 4: "auto"}.get(trigger, "other"),
                           "label": f"{how} (página {pi + 1})" if multi else how,
                           "instances": [{"id": eid, "x": ev.get("x", 0), "y": ev.get("y", 0)}]}
                    menu.choices.append(m.MenuChoice(line=self.ln(rel), text=text, condition=cond, ref=ref,
                                                     block=[self.stmt(m.Jump, hub_ctx, target=label)]))
        if auto.entries:
            hub.block.append(auto)
        hub.block.append(menu)
        self.files.append({"path": rel, "stmts": stmts, "title": name})

    def convert_commons(self) -> None:
        rel = self.path("CommonEvents")
        stmts = []
        for c in self.commons:
            if not c:
                continue
            label = self.common_label(c["id"])
            ctx = Ctx(file=rel, base=label, exit=None, where=c.get("name") or f"evento común {c['id']}",
                      kind="common")
            trig = c.get("trigger", 0)
            title = c.get("name") or f"Evento común {c['id']}"
            st = m.Label(file=rel, line=self.ln(rel), name=label, title=title, kind="common")
            st.block = self.page_body(c.get("list") or [], ctx)
            if trig == 2 and c.get("list"):
                self.warn(f"El evento común '{title}' es un proceso paralelo: se analiza como si corriera "
                          "una vez, en el momento en que se enciende su interruptor.", "info", rel, st.line)
            stmts.append(st)
        if stmts:
            self.files.append({"path": rel, "stmts": stmts, "title": "Eventos comunes"})

    def convert_troops(self) -> None:
        rel = self.path("Troops")
        stmts = []
        for t in self.troops:
            if not t:
                continue
            label = self.troop_label(t["id"])
            ctx = Ctx(file=rel, base=label, exit=None, where=f"batalla {t.get('name') or t['id']}")
            st = m.Label(file=rel, line=self.ln(rel), name=label, title=f"Batalla: {t.get('name') or t['id']}",
                         kind="troop")
            for pg in t.get("pages") or []:
                body, _ = self.block(pg.get("list") or [], 0, 0, ctx)
                st.block += body
            if not _ends(st.block):
                st.block.append(self.stmt(m.Return, ctx))
            stmts.append(st)
        if stmts:
            self.files.append({"path": rel, "stmts": stmts, "title": "Tropas"})

    def convert_system(self) -> None:
        rel = self.path("System")
        ctx = Ctx(file=rel, base="start", exit=None)
        stmts: list[m.Stmt] = []
        for a in self.actors:
            if a and a.get("name"):
                stmts.append(self.stmt(m.Define, ctx, name=f"actor{a['id']}",
                                       expr=f"Character({json.dumps(a['name'], ensure_ascii=False)})"))
        start_map = self.system.get("startMapId")
        start = m.Label(file=rel, line=self.ln(rel), name="start", title="Nueva partida", kind="start")
        if start_map:
            start.block.append(self.stmt(m.Jump, ctx, target=self.map_label(start_map)))
        else:
            self.warn(f"{rel} no indica el mapa inicial (puede que lo elija un script o un plugin).", "warning", rel)
        stmts.append(start)
        # valores iniciales: al final, porque se juntan mientras se convierten los eventos
        for name, (value, title) in sorted(self.vars.items(), key=lambda kv: _var_order(kv[0])):
            stmts.append(self.stmt(m.Default, ctx, name=name, expr=value, title=title))
        self.files.insert(0, {"path": rel, "stmts": stmts, "title": "Sistema"})

    def run(self) -> None:
        if not self.system:
            self.warn(f"No se pudo leer {self.path('System')}.", "error", self.path("System"))
        map_ids = [mi["id"] for mi in sorted((x for x in self.map_infos if x), key=lambda x: x.get("order", 0))]
        for mid in map_ids:
            self.convert_map(mid)
        self.convert_commons()
        self.convert_troops()
        self.convert_system()
        lang = "Ruby" if self.rgss else "JavaScript"
        if self.scripts:
            self.warn(f"{self.scripts} comandos de script ({lang}) no se pueden seguir: si cambian interruptores, "
                      "variables o el mapa, el análisis no lo ve.", "info")
        if self.rgss:
            rtp = self.ini_rtp()
            if rtp and not any(f.startswith("graphics/") for f in self._lower):
                self.warn(f"El juego usa el RTP «{rtp}» (los gráficos estándar de RPG Maker {self.rgss}, que se "
                          "instalan aparte) y no trae gráficos propios: los mapas y personajes no se pueden dibujar.",
                          "warning", self._lower.get("game.ini"))
            scripts = self.load("Scripts")
            n = len([s for s in scripts or [] if s])
            if n:
                self.warn(f"El juego trae {n} scripts de Ruby (Scripts{self.ext}). Si alguno cambia cómo se muestran "
                          "los mensajes o agrega sistemas propios, el análisis no lo sigue.", "info",
                          self.path("Scripts"))
            if self.rgss in ("VX", "VX Ace"):
                self.warn(f"El soporte de RPG Maker {self.rgss} se probó con juegos de ejemplo generados, no con "
                          "juegos comerciales: si algo no cuadra, avisá.", "info")
        if self.plugin_cmds:
            self.warn(f"{self.plugin_cmds} comandos de plugin: lo que hacen depende del plugin y no se sigue.", "info")


def _first_label(cmds: list[dict], name: str) -> int | None:
    """Posición de la primera "Etiqueta" con ese nombre exacto (mayúsculas incluidas) en la lista."""
    for j, c in enumerate(cmds):
        if (c or {}).get("code") == 118 and str(((c or {}).get("parameters") or [""])[0]) == name:
            return j
    return None


def _merge_known(known: dict[int, frozenset], states: list[dict[int, frozenset]]) -> None:
    """Después de ramas (if / opciones / bucle): una variable sigue conocida si lo está en todas."""
    merged = {}
    for var in set.intersection(*(set(st) for st in states)):
        vals = frozenset().union(*(st[var] for st in states))
        if len(vals) <= 8:
            merged[var] = vals
    known.clear()
    known.update(merged)


def _ends(stmts: list[m.Stmt]) -> bool:
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, (m.Jump, m.Return)):
        return True
    if isinstance(last, m.If) and last.entries and last.entries[-1].condition is None:
        return all(_ends(e.block) for e in last.entries)
    return isinstance(last, m.Python) and ENDS_GAME in last.code


def _var_order(name: str) -> tuple:
    mt = re.match(r"([a-z_]+?)(\d+)", name)
    order = {"s": 0, "v": 1, "ss_m": 2, "item": 3, "arma": 4, "armadura": 5, "grupo": 6}
    if mt:
        return (order.get(mt.group(1), 9), int(mt.group(2)), name)
    return (8, 0, name)


def convert(src) -> dict:
    """Convierte el proyecto. Devuelve archivos con sus sentencias, avisos y datos del juego."""
    cv = Converter(src)
    cv.run()
    return {
        "files": cv.files,
        "warnings": cv.warnings,
        "meta": {
            "name": cv.system.get("gameTitle") or None,
            "version": cv.version,
            "screen": _screen(cv.system),
            "currency": cv.currency,
        },
        "map_names": cv.map_names,
        "inventory": cv.inventory(),
    }


def _screen(system: dict) -> list[int]:
    adv = system.get("advanced") or {}
    w, h = adv.get("screenWidth"), adv.get("screenHeight")
    if isinstance(w, int) and isinstance(h, int) and w and h:
        return [w, h]
    return [816, 624]
