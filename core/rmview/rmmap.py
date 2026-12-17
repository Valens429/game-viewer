"""Datos para dibujar un mapa de RPG Maker en la pestaña Jugar (sin moverse: solo la vista).

Devuelve las capas de tiles, las imágenes del tileset y, por cada evento, el gráfico de cada página
con la condición (en Python) que la activa. El dibujo lo hace el navegador (web/src/rmmap.ts).
Funciona con XP (tiles de 32 px, 7 autotiles), con VX Ace (32 px, A1–A5 y B–E, igual que MV) y con
MV/MZ (48 px, A1–A5 y B–E). VX usa los mismos ids que VX Ace, pero las imágenes son siempre
Graphics/System/TileA1…TileE y la marca de "encima" está en System.rvdata (passages).
"""

from __future__ import annotations

from .rmdata import Converter, Ctx

IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
MV_SETS = ("A1", "A2", "A3", "A4", "A5", "B", "C", "D", "E")


class MapViews:
    """Un conversor por juego abierto (cargarlo lee todos los datos una vez)."""

    def __init__(self, src) -> None:
        self.cv = Converter(src)
        self.lower = {f.lower(): f for f in src.files()}
        self.rgss = self.cv.rgss  # None (MV/MZ), "XP", "VX" o "VX Ace"
        self.xp = self.rgss == "XP"
        # XP/VX/VX Ace: 32 px; MV: 48 px; MZ: 48 px salvo que el juego elija otro tamaño (System.json → tileSize)
        self.tile = 32 if self.rgss else int(self.cv.system.get("tileSize") or 48)
        self.tilesets = self.cv.load("Tilesets") or []
        self.cache: dict[int, dict | None] = {}

    def image(self, folder: str, name: str | None) -> str | None:
        """Nombre de imagen sin extensión (como lo guarda el juego) → archivo real."""
        if not name:
            return None
        base = (f"Graphics/{folder}/" if self.rgss else f"img/{folder.lower()}/") + name
        for ext in IMG_EXT:
            f = self.lower.get((base + ext).lower())
            if f:
                return f
        return None

    def view(self, map_id: int) -> dict | None:
        if map_id not in self.cache:
            self.cache[map_id] = self._view(map_id)
        return self.cache[map_id]

    def _view(self, map_id: int) -> dict | None:
        data = self.cv.load(f"Map{map_id:03d}")
        if not isinstance(data, dict):
            return None
        w, h = data.get("width") or 0, data.get("height") or 0
        raw = data.get("data")
        cells = raw.get("data") if isinstance(raw, dict) else raw
        if not isinstance(cells, list):
            cells = []
        ts_id = data.get("tilesetId") or 0
        ts = self.tilesets[ts_id] if 0 <= ts_id < len(self.tilesets) and self.tilesets[ts_id] else {}
        out: dict = {
            "id": map_id, "name": self.cv.map_names.get(map_id, ""), "engine": "XP" if self.xp else "MV",
            "tile": self.tile, "width": w, "height": h,
            # cuánto se suben los personajes sobre su tile: XP 0, VX y VX Ace 4 px, MV y MZ 6 px
            "shiftY": 0 if self.xp else 4 if self.rgss else 6,
            # MV/MZ: 4 capas de tiles (+ sombras y regiones); VX Ace: 3 (la cuarta son sombras y regiones); VX: no se dibuja
            "layers": 3 if self.rgss else 4,
            "data": cells,
        }
        if self.xp:
            pri = ts.get("priorities")
            out["tileset"] = {
                "image": self.image("Tilesets", ts.get("tilesetName")),
                "autotiles": [self.image("Autotiles", n) for n in (ts.get("autotileNames") or [])[:7]],
                "priorities": pri.get("data") if isinstance(pri, dict) else [],
            }
            out["panorama"] = self.image("Panoramas", ts.get("panoramaName"))
        else:
            if self.rgss == "VX":  # sin Tilesets: imágenes fijas y la marca de "encima" en System
                flags = self.cv.system.get("passages") or []
                images = [self.image("System", f"Tile{n}") for n in MV_SETS]
            else:
                flags = ts.get("flags") or []
                images = [self.image("Tilesets", n) for n in (ts.get("tilesetNames") or [])[:9]]
            out["tileset"] = {"images": images, "flags": flags.get("data") if isinstance(flags, dict) else flags}
            pname = data.get("parallaxName") or ""
            out["panorama"] = self.image("Parallaxes", pname) if data.get("parallaxShow", True) else None
            # cómo se mueve el fondo (como en MV): "!" = pegado al mapa; con bucle = mosaico a media velocidad;
            # sin bucle = fijo (en los juegos de "parallax mapping" es el dibujo del mapa entero)
            out["panoMode"] = ("map" if pname.startswith("!")
                               else "half" if data.get("parallaxLoopX") or data.get("parallaxLoopY") else "fixed")
        sysd = self.cv.system
        start = None
        if sysd.get("startMapId") == map_id:
            start = [sysd.get("startX", 0), sysd.get("startY", 0)]
        out["start"] = start
        # el que encabeza el grupo, para dibujarlo en el punto de inicio
        party = sysd.get("partyMembers") or []
        actors = self.cv.actors
        leader = actors[party[0]] if party and 0 <= party[0] < len(actors) and actors[party[0]] else {}
        out["player"] = {"char": self.image("Characters", leader.get("characterName")),
                         "single": (leader.get("characterName") or "").startswith("$"),
                         "index": leader.get("characterIndex", 0)}
        out["events"] = self._events(map_id, data)
        return out

    def _events(self, map_id: int, data: dict) -> list[dict]:
        evs = []
        for ev in data.get("events") or []:
            if not ev:
                continue
            ctx = Ctx(file="", base="", exit=None, map_id=map_id, ev_id=ev["id"], where="")
            pages = []
            for pg in ev.get("pages") or []:
                g = pg.get("image") or pg.get("graphic") or {}
                folder = "Characters"
                pages.append({
                    "cond": " and ".join(self.cv.page_condition(pg.get("conditions") or {}, ctx)) or None,
                    "char": self.image(folder, g.get("characterName")),
                    "single": (g.get("characterName") or "").startswith("$"),
                    "obj": (g.get("characterName") or "").lstrip("$").startswith("!"),
                    "index": g.get("characterIndex", 0),
                    "dir": g.get("direction", 2),
                    "pattern": g.get("pattern", 0 if self.xp else 1),
                    "tile": g.get("tileId", 0),
                    "opacity": g.get("opacity", 255),
                    "blend": g.get("blendType", 0),
                    # XP no tiene priorityType: "siempre encima" equivale a encima de los personajes
                    "priority": pg.get("priorityType", 2 if pg.get("alwaysOnTop") else 1),
                })
            evs.append({"id": ev["id"], "name": ev.get("name") or "", "x": ev.get("x", 0), "y": ev.get("y", 0),
                        "pages": pages})
        return evs

    def files(self, view: dict) -> set[str]:
        """Imágenes que usa el mapa (para permitir servirlas)."""
        out = set()
        ts = view.get("tileset") or {}
        for f in [ts.get("image"), *(ts.get("autotiles") or []), *(ts.get("images") or []), view.get("panorama"),
                  (view.get("player") or {}).get("char")]:
            if f:
                out.add(f)
        for ev in view["events"]:
            for pg in ev["pages"]:
                if pg["char"]:
                    out.add(pg["char"])
        return out
