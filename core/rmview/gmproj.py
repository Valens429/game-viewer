"""GameMaker: proyectos fuente (`.yyp` de GameMaker Studio 2.3+ y de GameMaker 2022–2024+).

Lee el proyecto tal como lo guarda el IDE (JSON con comas finales, un `.yy` por recurso) y devuelve lo mismo que
`gmwin.GameMakerData` para un `data.win`: el mismo resumen, las mismas rooms y los mismos archivos virtuales
(`sprites/<nombre>/<n>.png`, `backgrounds/<tileset>.png`, `fonts/<nombre>.png`, `sounds/<nombre>.<ext>`), así el
análisis y la web no distinguen de dónde salió el juego.

Formatos: 2.3 (claves `name`/`resourceType`) y 2024 (claves `%Name`, `$GMRoom`…); se usan los campos que tienen
los dos. Nada del proyecto se modifica.
"""

from __future__ import annotations

import json
import re
from typing import Callable

from .gmwin import TILE_INDEX, gm_color

PROJECT_EXT = ".yyp"

# tipo de evento → prefijo del archivo .gml (Create_0.gml, Step_0.gml, Alarm_3.gml…)
EVENT_TYPES = {
    0: "Create", 1: "Destroy", 2: "Alarm", 3: "Step", 4: "Collision", 5: "Keyboard", 6: "Mouse", 7: "Other",
    8: "Draw", 9: "KeyPress", 10: "KeyRelease", 11: "Trigger", 12: "CleanUp", 13: "Gesture", 14: "PreCreate",
}

_TRAILING = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')


class ProjectError(Exception):
    pass


def loads(text: str):
    """JSON del IDE de GameMaker: igual que JSON pero con comas antes de `}` y `]`."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return json.loads(_TRAILING.sub(lambda m: m.group(1) or m.group(2), text))


def _name(d: dict | None) -> str | None:
    """Nombre de un recurso o de una referencia ({"name", "path"})."""
    if not isinstance(d, dict):
        return None
    return d.get("%Name") or d.get("name")


def _kind(d: dict) -> str:
    """GMRTileLayer, GMRInstance… (2024 lo pone como clave "$GMRTileLayer"; 2.3 en "resourceType")."""
    rt = d.get("resourceType")
    if rt:
        return rt
    return next((k[1:] for k in d if k.startswith("$")), "")


def _num(v) -> float:
    v = float(v or 0)
    return int(v) if v.is_integer() else round(v, 4)


def decode_tiles(tiles: dict) -> list[int]:
    """Datos de una capa de tiles del .yy: comprimidos (TileDataFormat 1: −n = repetir n veces el siguiente,
    +n = n valores sueltos) o la lista entera (TileSerialiseData). El vacío del editor (bit 31) queda como 0."""
    w, h = int(tiles.get("SerialiseWidth", 0)), int(tiles.get("SerialiseHeight", 0))
    if tiles.get("TileDataFormat") == 1:
        packed = tiles.get("TileCompressedData") or []
        vals: list[int] = []
        i = 0
        while i < len(packed):
            n = int(packed[i])
            i += 1
            if n < 0:
                if i < len(packed):
                    vals.extend([int(packed[i])] * -n)
                i += 1
            else:
                vals.extend(int(x) for x in packed[i:i + n])
                i += n
    else:
        vals = [int(x) for x in tiles.get("TileSerialiseData") or []]
    vals = [0 if (v & 0xFFFFFFFF) & 0x80000000 else v & 0xFFFFFFFF for v in vals]
    n = w * h
    return (vals + [0] * n)[:n]


class GameMakerProject:
    """Un proyecto de GameMaker abierto desde su carpeta. `open_file(rel)` lee un archivo (rutas relativas a la
    carpeta del juego, con "/"); `files` es la lista de todos."""

    kind = "project"

    def __init__(self, path: str, open_file: Callable[[str], bytes | None], files: list[str]):
        self.path = path
        self.dir = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        self.open_file = open_file
        self.files = files
        self.known = set(files)
        self.lower = {f.lower(): f for f in files}
        self.warnings: list[str] = []
        raw = open_file(path)
        if raw is None:
            raise ProjectError(f"No se encontró {path}")
        try:
            self.yyp = loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ProjectError(f"el .yyp no es JSON válido: {exc}") from exc
        if not isinstance(self.yyp, dict) or not isinstance(self.yyp.get("resources"), list):
            raise ProjectError("el .yyp no tiene la lista de recursos")
        self.virtual: dict[str, str] = {}  # archivo virtual → archivo real del proyecto
        self.res: dict[str, dict[str, dict]] = {k: {} for k in
                                                 ("sprites", "tilesets", "objects", "rooms", "scripts", "sounds",
                                                  "fonts", "paths", "sequences", "timelines", "shaders", "notes",
                                                  "extensions", "animcurves", "particles")}
        self._load()

    # --- lectura de archivos
    def _file(self, rel: str) -> str | None:
        """Ruta real (sin importar mayúsculas) de un archivo del proyecto."""
        rel = (self.dir + rel).replace("\\", "/")
        return rel if rel in self.known else self.lower.get(rel.lower())

    def _json(self, rel: str) -> dict | None:
        f = self._file(rel)
        data = self.open_file(f) if f else None
        if data is None:
            return None
        try:
            out = loads(data.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            self.warnings.append(f"No se pudo leer {rel}: {exc}")
            return None
        return out if isinstance(out, dict) else None

    def _load(self) -> None:
        for entry in self.yyp["resources"]:
            ref = entry.get("id") if isinstance(entry, dict) else None
            name, path = _name(ref), (ref or {}).get("path")
            if not name or not path:
                continue
            group = path.split("/", 1)[0]
            if group not in self.res:
                continue
            if group in ("sprites", "tilesets", "objects", "rooms", "sounds", "fonts"):
                data = self._json(path)
                if data is None:
                    self.warnings.append(f"Falta el archivo {path} ({name}).")
                    continue
            else:
                data = {}
            data["__path"] = path
            self.res[group][name] = data
        self._build_virtual()

    def _frame_files(self, name: str) -> list[str]:
        spr = self.res["sprites"].get(name)
        if not spr:
            return []
        base = spr["__path"].rsplit("/", 1)[0]
        out = []
        for fr in spr.get("frames") or []:
            f = self._file(f"{base}/{_name(fr)}.png")
            if f:
                out.append(f)
        return out

    def _build_virtual(self) -> None:
        for name in self.res["sprites"]:
            for i, f in enumerate(self._frame_files(name)):
                self.virtual[f"sprites/{name}/{i}.png"] = f
        for name, ts in self.res["tilesets"].items():
            frames = self._frame_files(_name(ts.get("spriteId")) or "")
            if frames:
                self.virtual[f"backgrounds/{name}.png"] = frames[0]
        for name, fnt in self.res["fonts"].items():
            base = fnt["__path"].rsplit("/", 1)[0]
            f = self._file(f"{base}/{name}.png")
            if f:
                self.virtual[f"fonts/{name}.png"] = f
        for name, snd in self.res["sounds"].items():
            base = snd["__path"].rsplit("/", 1)[0]
            file = snd.get("soundFile") or ""
            f = self._file(f"{base}/{file}") if file else None
            if f:
                ext = "." + f.rsplit(".", 1)[-1].lower() if "." in f.rsplit("/", 1)[-1] else ".wav"
                self.virtual[f"sounds/{name}{ext}"] = f

    def allows(self, rel: str) -> bool:
        return rel in self.virtual

    def read(self, rel: str) -> bytes:
        real = self.virtual.get(rel)
        data = self.open_file(real) if real else None
        if data is None:
            raise KeyError(rel)
        return data

    # --- sprites y tilesets
    def _sprite(self, name: str) -> dict:
        spr = self.res["sprites"].get(name) or {}
        w, h = int(spr.get("width") or 0), int(spr.get("height") or 0)
        seq = spr.get("sequence") or {}
        if "xorigin" in seq:
            origin = [int(seq.get("xorigin") or 0), int(seq.get("yorigin") or 0)]
        else:  # 2.3 sin secuencia: 0..8 son las 9 posiciones del editor
            o = int(spr.get("origin") or 0)
            origin = [(0, w // 2, w - 1)[o % 3] if o < 9 else 0, (0, h // 2, h - 1)[o // 3] if o < 9 else 0]
        frames = len(self._frame_files(name))
        speed = _num(seq.get("playbackSpeed", 15))
        return {"name": name, "width": w, "height": h, "origin": origin, "frames": frames,
                "kind": "normal", "speed": speed, "file": f"sprites/{name}/0.png" if frames else None}

    def _tileset_geometry(self, name: str | None) -> dict:
        ts = self.res["tilesets"].get(name or "")
        if not ts:
            return {"tileset": name, "file": None, "tile": None, "border": [0, 0], "columns": 0}
        tw, th = int(ts.get("tileWidth") or 0), int(ts.get("tileHeight") or 0)
        xo, yo = int(ts.get("tilexoff") or 0), int(ts.get("tileyoff") or 0)
        hs, vs = int(ts.get("tilehsep") or 0), int(ts.get("tilevsep") or 0)
        spr = self.res["sprites"].get(_name(ts.get("spriteId")) or "") or {}
        sw = int(spr.get("width") or 0)
        cols = max(1, (sw - xo + hs) // (tw + hs)) if tw + hs > 0 and sw else 0
        file = f"backgrounds/{name}.png" if f"backgrounds/{name}.png" in self.virtual else None
        return {"tileset": name, "file": file, "tile": [tw, th] if tw and th else None, "border": [0, 0],
                "columns": cols, "origin": [xo, yo], "step": [tw + hs, th + vs]}

    # --- rooms
    def room(self, name: str) -> dict | None:
        rm = self.res["rooms"].get(name)
        if rm is None:
            return None
        settings = rm.get("roomSettings") or {}
        views = rm.get("viewSettings") or {}
        warnings: list[str] = []
        out: dict = {
            "name": name, "caption": None,
            "width": int(settings.get("Width") or 0), "height": int(settings.get("Height") or 0),
            "speed": 0, "persistent": bool(settings.get("persistent")), "color": None,
            "creation_code": bool(rm.get("creationCodeFile")), "views_enabled": bool(views.get("enableViews")),
            "views": [], "layers": [], "instances": [], "warnings": warnings,
        }
        for v in rm.get("views") or []:
            if v.get("visible"):
                out["views"].append({"x": int(v.get("xview", 0)), "y": int(v.get("yview", 0)),
                                     "w": int(v.get("wview", 0)), "h": int(v.get("hview", 0)),
                                     "port": [int(v.get(k, 0)) for k in ("xport", "yport", "wport", "hport")]})
        ids: dict[str, int] = {}

        def walk(layers: list, parent_visible: bool) -> None:
            for lay in layers or []:
                if not isinstance(lay, dict):
                    continue
                visible = parent_visible and bool(lay.get("visible", True))
                item = self._layer(lay, visible, out, ids, warnings)
                if item is not None:
                    out["layers"].append(item)
                walk(lay.get("layers") or [], visible)

        walk(rm.get("layers") or [], True)
        if rm.get("parentRoom"):
            warnings.append(f"La room hereda de {_name(rm['parentRoom'])}: lo heredado todavía no se combina.")
        out["layers"].sort(key=lambda lay: -lay["depth"])
        return out

    def _layer(self, lay: dict, visible: bool, out: dict, ids: dict[str, int], warnings: list[str]) -> dict | None:
        kind = _kind(lay)
        types = {"GMRBackgroundLayer": "background", "GMRInstanceLayer": "instances", "GMRAssetLayer": "assets",
                 "GMRTileLayer": "tiles", "GMREffectLayer": "effect", "GMRPathLayer": "path"}
        if kind not in types:
            return None  # carpetas de capas (GMRLayer): sus subcapas se leen aparte
        item = {"name": _name(lay) or "", "id": len(out["layers"]), "type": types[kind],
                "depth": int(lay.get("depth") or 0), "x": _num(lay.get("x")), "y": _num(lay.get("y")),
                "hspeed": _num(lay.get("hspeed")), "vspeed": _num(lay.get("vspeed")), "visible": visible}
        if kind == "GMRBackgroundLayer":
            spr = _name(lay.get("spriteId"))
            item["background"] = {
                "visible": True, "foreground": False, "sprite": spr if spr in self.res["sprites"] else None,
                "htiled": bool(lay.get("htiled")), "vtiled": bool(lay.get("vtiled")),
                "stretch": bool(lay.get("stretch")), "color": gm_color(int(lay.get("colour", 0xFFFFFFFF))),
                "frame": 0, "speed": _num(lay.get("animationFPS")),
            }
        elif kind == "GMRInstanceLayer":
            item["instances"] = []
            for inst in lay.get("instances") or []:
                obj_name = _name(inst.get("objectId"))
                obj = self.res["objects"].get(obj_name or "")
                iname = _name(inst) or f"inst_{len(ids)}"
                iid = ids.setdefault(iname, 100000 + len(ids))
                spr = _name(obj.get("spriteId")) if obj else None
                out["instances"].append({
                    "id": iid, "name": iname, "object": obj_name, "sprite": spr if spr in self.res["sprites"] else None,
                    "visible": bool(obj.get("visible", True)) if obj else True,
                    "x": _num(inst.get("x")), "y": _num(inst.get("y")),
                    "sx": _num(inst.get("scaleX", 1)), "sy": _num(inst.get("scaleY", 1)),
                    "rot": _num(inst.get("rotation")), "color": gm_color(int(inst.get("colour", 0xFFFFFFFF))),
                    "frame": int(inst.get("imageIndex") or 0), "speed": _num(inst.get("imageSpeed", 1)),
                    "creation_code": bool(inst.get("hasCreationCode")),
                })
                item["instances"].append(iid)
                if obj is None and obj_name:
                    warnings.append(f"La instancia {iname} usa el objeto {obj_name}, que no está en el proyecto.")
        elif kind == "GMRAssetLayer":
            sprites, tiles = [], []
            for a in lay.get("assets") or []:
                ak = _kind(a)
                spr = _name(a.get("spriteId"))
                if ak == "GMRSpriteGraphic":
                    sprites.append({"name": _name(a), "sprite": spr if spr in self.res["sprites"] else None,
                                    "x": _num(a.get("x")), "y": _num(a.get("y")),
                                    "sx": _num(a.get("scaleX", 1)), "sy": _num(a.get("scaleY", 1)),
                                    "color": gm_color(int(a.get("colour", 0xFFFFFFFF))),
                                    "frame": int(_num(a.get("headPosition"))), "rot": _num(a.get("rotation"))})
                elif ak == "GMRGraphic":  # tile suelto (rooms importadas de 1.x)
                    u0, v0 = int(a.get("u0") or 0), int(a.get("v0") or 0)
                    tiles.append({"x": _num(a.get("x")), "y": _num(a.get("y")), "source": spr,
                                  "file": f"sprites/{spr}/0.png" if f"sprites/{spr}/0.png" in self.virtual else None,
                                  "sx": u0, "sy": v0, "w": int(a.get("u1") or 0) - u0, "h": int(a.get("v1") or 0) - v0,
                                  "depth": item["depth"], "scale": [_num(a.get("scaleX", 1)), _num(a.get("scaleY", 1))],
                                  "color": gm_color(int(a.get("colour", 0xFFFFFFFF)))})
            item["assets"] = {"tiles": tiles, "sprites": sprites}
        elif kind == "GMRTileLayer":
            t = lay.get("tiles") or {}
            data = decode_tiles(t)
            geo = self._tileset_geometry(_name(lay.get("tilesetId")))
            item["tiles"] = {**geo, "w": int(t.get("SerialiseWidth") or 0), "h": int(t.get("SerialiseHeight") or 0),
                             "data": data}
        return item

    # --- resumen (las mismas claves que GameMakerData.summary)
    # --- código: los .gml tal cual están en el proyecto
    @property
    def _code_files(self) -> dict[str, str]:
        if not hasattr(self, "_codes"):
            self._codes = {}
            for f in self.files:
                if f.startswith(self.dir) and f.lower().endswith(".gml"):
                    name = _code_name(f[len(self.dir):])
                    if name:
                        self._codes[name] = f
        return self._codes

    def code_list(self) -> list[dict]:
        from .gmcode import describe
        objects, rooms = set(self.res["objects"]), set(self.res["rooms"])
        return [describe(n, objects, rooms) for n in sorted(self._code_files)]

    def code_text(self, name: str) -> dict | None:
        from . import gml
        from .gmcode import describe
        f = self._code_files.get(name)
        data = self.open_file(f) if f else None
        if data is None:
            return None
        text = data.decode("utf-8-sig", "replace").replace("\r\n", "\n")
        _, errors = gml.parse(text)
        return {**describe(name, set(self.res["objects"]), set(self.res["rooms"])), "source": "project",
                "file": f[len(self.dir):], "text": text,
                "warnings": [f"línea {e.line}: {e.message}" for e in errors[:20]], "unresolved": 0}

    def code_tree(self, name: str):
        """El código de un .gml como árbol (con las líneas del archivo)."""
        from . import gml
        f = self._code_files.get(name)
        data = self.open_file(f) if f else None
        if data is None:
            return None
        tree, _ = gml.parse(data.decode("utf-8-sig", "replace").replace("\r\n", "\n"))
        return tree

    def summary(self) -> dict:
        y = self.yyp
        win = self._json("options/windows/options_windows.yy") or {}
        name = _name(y)
        display = win.get("option_windows_display_name") or name
        ide = (y.get("MetaData") or {}).get("IDEVersion")
        order = [_name(n.get("roomId")) for n in y.get("RoomOrderNodes") or [] if isinstance(n, dict)]
        order = [r for r in order if r in self.res["rooms"]]
        rooms = []
        for rn, rm in self.res["rooms"].items():
            st = rm.get("roomSettings") or {}
            rooms.append({"name": rn, "caption": None, "width": int(st.get("Width") or 0),
                          "height": int(st.get("Height") or 0)})
        window = None
        first = self.res["rooms"].get(order[0]) if order else None
        if first:
            st = first.get("roomSettings") or {}
            port = next((v for v in first.get("views") or [] if v.get("visible")), None)
            if (first.get("viewSettings") or {}).get("enableViews") and port:
                window = [int(port.get("wport", 0)), int(port.get("hport", 0))]
            else:
                window = [int(st.get("Width") or 0), int(st.get("Height") or 0)]
        gml = [f for f in self.files if f.lower().endswith(".gml") and f.startswith(self.dir)]
        objects = []
        for on, ob in self.res["objects"].items():
            spr = _name(ob.get("spriteId"))
            objects.append({"name": on, "sprite": spr if spr in self.res["sprites"] else None,
                            "visible": bool(ob.get("visible", True)), "parent": _name(ob.get("parentObjectId")),
                            "persistent": bool(ob.get("persistent")),
                            "events": [_event_name(ev) for ev in ob.get("eventList") or []]})
        sounds = []
        for sn, sd in self.res["sounds"].items():
            file = next((k for k in self.virtual if k.startswith(f"sounds/{sn}.")), None)
            vol = sd.get("volume")
            sounds.append({"name": sn, "file": file, "source": sd.get("soundFile") or None,
                           "group": _name(sd.get("audioGroupId")) or "audiogroup_default",
                           "embedded": int(sd.get("compression") or 0) == 0,
                           "volume": round(float(vol), 3) if isinstance(vol, (int, float)) else None})
        backgrounds = []
        for tn, ts in self.res["tilesets"].items():
            tw, th = int(ts.get("tileWidth") or 0), int(ts.get("tileHeight") or 0)
            backgrounds.append({"name": tn, "tile": [tw, th] if tw and th else None,
                                "file": f"backgrounds/{tn}.png" if f"backgrounds/{tn}.png" in self.virtual else None})
        fonts = [{"name": fn, "display": fd.get("fontName"), "size": fd.get("size"),
                  "file": f"fonts/{fn}.png" if f"fonts/{fn}.png" in self.virtual else None}
                 for fn, fd in self.res["fonts"].items()]
        groups = [_name(g) for g in y.get("AudioGroups") or [] if _name(g)]
        return {
            "file": self.path, "source": "project",
            "name": display, "internal_name": name, "bytecode": None,
            "version": f"Proyecto de GameMaker {ide}" if ide else "Proyecto de GameMaker",
            "version_guess": ide, "yyc": False, "debug": None, "window": window, "steam_app_id": None,
            "chunks": {},
            "counts": {
                "sprites": len(self.res["sprites"]), "backgrounds": len(self.res["tilesets"]),
                "fonts": len(self.res["fonts"]), "sounds": len(self.res["sounds"]),
                "rooms": len(self.res["rooms"]), "objects": len(self.res["objects"]),
                "scripts": len(self.res["scripts"]), "code": len(gml), "strings": 0,
                "textures": 0, "external_textures": 0,
            },
            "start_room": order[0] if order else None,
            "room_order": order,
            "rooms": rooms,
            "objects": objects,
            "scripts": list(self.res["scripts"]),
            "sprites": [self._sprite(n) for n in self.res["sprites"]],
            "backgrounds": backgrounds,
            "fonts": fonts,
            "sounds": sounds,
            "audio_groups": groups,
            "textures": [],
        }


def _code_name(rel: str) -> str | None:
    """Ruta de un .gml del proyecto → el nombre que tiene ese código en un juego compilado."""
    parts = rel.split("/")
    stem = parts[-1][:-4] if parts[-1].lower().endswith(".gml") else None
    if stem is None or len(parts) != 3:
        return None
    group, owner = parts[0], parts[1]
    if group == "objects":
        return f"gml_Object_{owner}_{stem}"
    if group == "scripts":
        return f"gml_GlobalScript_{owner}"
    if group == "rooms":
        if stem == "RoomCreationCode":
            return f"gml_Room_{owner}_Create"
        if stem.startswith("InstanceCreationCode_"):
            return f"gml_RoomCC_{owner}_{stem[len('InstanceCreationCode_'):]}_Create"
    if group == "timelines":
        return f"gml_Timeline_{owner}_{stem}"
    return None


def _event_name(ev: dict) -> str:
    """Create_0, Step_2, Collision_obj_pared… como el archivo .gml del evento."""
    et, num = int(ev.get("eventType") or 0), int(ev.get("eventNum") or 0)
    base = EVENT_TYPES.get(et, f"Event{et}")
    if et == 4:
        return f"{base}_{_name(ev.get('collisionObjectId')) or num}"
    return f"{base}_{num}"


def project_file(files: list[str]) -> str | None:
    """El .yyp de un proyecto, en la raíz de la carpeta."""
    found = [f for f in files if "/" not in f and f.lower().endswith(PROJECT_EXT)]
    return sorted(found)[0] if found else None


__all__ = ["GameMakerProject", "ProjectError", "decode_tiles", "loads", "project_file", "TILE_INDEX"]
