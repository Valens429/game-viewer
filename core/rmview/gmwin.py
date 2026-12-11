"""GameMaker: lector del `data.win` (y `game.unx` / `game.ios` / `game.droid`) de un juego compilado.

El archivo es un contenedor `FORM` con chunks (`GEN8`, `STRG`, `SPRT`, `TPAG`, `TXTR`, `SOND`, `AUDO`, `ROOM`…).
Los punteros son posiciones absolutas dentro del archivo y las cadenas apuntan al texto dentro de `STRG`
(con su largo en los 4 bytes anteriores). Escrito a partir de la estructura del formato, sin código de otros
proyectos.

Cambia casi con cada versión de GameMaker, así que cada lista se lee midiendo el tamaño de sus entradas
(la distancia entre punteros) en vez de suponer una versión, y cada chunk se lee por separado: si uno no se
entiende se avisa y se sigue con el resto.

Texturas:
- PNG (GameMaker: Studio 1.x y 2.x),
- `fioq`: QOI en su versión preliminar (la que adoptó GameMaker en 2022),
- `2zoq`: ese mismo QOI comprimido con BZip2,
- texturas externas (2022.9+): `data/tex/<grupo>_<n>.yytex`, con el mismo formato adentro.

Nada del juego se ejecuta: solo se leen datos.
"""

from __future__ import annotations

import bz2
import struct
import zlib
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

# Juegos compilados de GameMaker: Windows, Linux/Ubuntu, macOS/iOS, Android.
DATA_FILES = ("data.win", "game.unx", "game.ios", "game.droid")


class GmError(Exception):
    pass


@dataclass
class TexPage:
    """Recorte de una textura (`TPAG`): de dónde se saca la imagen y dónde va dentro del sprite."""
    sx: int
    sy: int
    sw: int
    sh: int
    tx: int
    ty: int
    tw: int
    th: int
    bw: int
    bh: int
    tex: int


@dataclass
class Texture:
    index: int
    ptr: int  # 0 si es externa
    width: int | None
    height: int | None
    external: str | None = None  # ruta del .yytex, relativa a la carpeta del juego


@dataclass
class Sprite:
    name: str
    width: int
    height: int
    origin: tuple[int, int]
    frames: list[int]  # posiciones de entradas de TPAG
    kind: str = "normal"  # normal, swf, spine, vector…
    speed: float | None = None


@dataclass
class Background:
    name: str
    tpag: int | None
    tile: tuple[int, int] | None = None
    border: tuple[int, int] = (0, 0)  # margen alrededor de cada tile dentro de la textura
    columns: int = 0
    count: int = 0


@dataclass
class Font:
    name: str
    display: str | None
    size: float | None
    tpag: int | None


@dataclass
class Sound:
    name: str
    file: str | None
    group: int
    audio_id: int
    volume: float | None


@dataclass
class Room:
    name: str
    caption: str | None
    width: int
    height: int
    ptr: int = 0


@dataclass
class GameObject:
    name: str
    sprite: int
    visible: bool = True
    persistent: bool = False
    parent: int = -100  # índice del objeto padre; -100 = sin padre


@dataclass
class DataWin:
    path: str
    info: dict = field(default_factory=dict)
    chunks: dict[str, tuple[int, int]] = field(default_factory=dict)
    tpag: dict[int, TexPage] = field(default_factory=dict)
    textures: list[Texture] = field(default_factory=list)
    sprites: list[Sprite] = field(default_factory=list)
    backgrounds: list[Background] = field(default_factory=list)
    fonts: list[Font] = field(default_factory=list)
    sounds: list[Sound] = field(default_factory=list)
    audio_groups: list[str] = field(default_factory=list)
    audio: list[tuple[int, int]] = field(default_factory=list)  # (posición, largo) en AUDO
    rooms: list[Room] = field(default_factory=list)
    objects: list[GameObject] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    room_order: list[int] = field(default_factory=list)
    code_entries: int = 0
    strings: int = 0
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ lectura básica
class _R:
    def __init__(self, data) -> None:
        self.d = data
        self.n = len(data)

    def u8(self, o: int) -> int:
        return self.d[o]

    def u16(self, o: int) -> int:
        return struct.unpack_from("<H", self.d, o)[0]

    def i16(self, o: int) -> int:
        return struct.unpack_from("<h", self.d, o)[0]

    def u32(self, o: int) -> int:
        return struct.unpack_from("<I", self.d, o)[0]

    def i32(self, o: int) -> int:
        return struct.unpack_from("<i", self.d, o)[0]

    def f32(self, o: int) -> float:
        return struct.unpack_from("<f", self.d, o)[0]

    def string(self, o: int) -> str | None:
        """Cadena a la que apunta el puntero guardado en `o`."""
        p = self.u32(o)
        if p < 4 or p >= self.n:
            return None
        ln = self.u32(p - 4)
        if ln > 1 << 20 or p + ln > self.n:
            return None
        return bytes(self.d[p:p + ln]).decode("utf-8", "replace")

    def ptr_list(self, o: int, limit: int = 1 << 20) -> list[int]:
        """Lista de punteros: cantidad + cantidad × posición absoluta."""
        if o == 0:  # lista que no existe (puntero nulo)
            return []
        count = self.u32(o)
        if count > limit or o + 4 + 4 * count > self.n:
            raise GmError(f"lista inválida en {o:#x}")
        return list(struct.unpack_from(f"<{count}I", self.d, o + 4)) if count else []


def read_chunks(r: _R) -> dict[str, tuple[int, int]]:
    if r.n < 8 or bytes(r.d[:4]) != b"FORM":
        raise GmError("no es un archivo de GameMaker (falta la cabecera FORM)")
    out: dict[str, tuple[int, int]] = {}
    pos = 8
    end = min(r.n, 8 + r.u32(4))
    while pos + 8 <= end:
        name = bytes(r.d[pos:pos + 4]).decode("latin-1")
        ln = r.u32(pos + 4)
        if not name.isalnum() or pos + 8 + ln > r.n:
            break
        out[name] = (pos + 8, ln)
        pos += 8 + ln
    return out


def _entry_sizes(ptrs: list[int], chunk_end: int) -> list[int]:
    sizes = [b - a for a, b in zip(ptrs, ptrs[1:])]
    if ptrs:
        sizes.append(chunk_end - ptrs[-1])
    return sizes


# ------------------------------------------------------------------ lectura del data.win
def parse(data, path: str = "data.win", open_extra: Callable[[str], bytes | None] | None = None) -> DataWin:
    r = _R(data)
    dw = DataWin(path=path)
    dw.chunks = read_chunks(r)
    if "GEN8" not in dw.chunks:
        raise GmError("al archivo le falta el chunk GEN8")
    steps = [("GEN8", _gen8), ("TPAG", _tpag), ("TXTR", _txtr), ("TGIN", _tgin), ("SPRT", _sprt),
             ("BGND", _bgnd), ("FONT", _font), ("AGRP", _agrp), ("SOND", _sond), ("AUDO", _audo),
             ("ROOM", _room), ("OBJT", _objt), ("SCPT", _scpt), ("CODE", _code), ("STRG", _strg)]
    for name, fn in steps:
        if name not in dw.chunks:
            continue
        try:
            fn(r, dw, *dw.chunks[name])
        except (GmError, struct.error, IndexError, ValueError) as exc:
            dw.warnings.append(f"No se pudo leer el chunk {name}: {exc}")
    dw.info["version_guess"] = _guess_version(dw)
    dw.info["yyc"] = dw.info.get("bytecode", 0) > 0 and dw.code_entries == 0 and bool(dw.scripts or dw.objects)
    return dw


def _gen8(r: _R, dw: DataWin, o: int, ln: int) -> None:
    info = dw.info
    info["debug"] = bool(r.u8(o))
    info["bytecode"] = r.u8(o + 1)
    info["filename"] = r.string(o + 4)
    info["config"] = r.string(o + 8)
    info["game_id"] = r.u32(o + 20)
    info["name"] = r.string(o + 40)
    info["major"], info["minor"], info["release"], info["build"] = struct.unpack_from("<4I", r.d, o + 44)
    info["window"] = [r.u32(o + 60), r.u32(o + 64)]
    info["display_name"] = r.string(o + 100)
    info["steam_app_id"] = r.i32(o + 120) if ln > 124 else 0
    ro = o + (128 if info["bytecode"] >= 14 else 124)
    if ro + 4 <= o + ln:
        count = r.u32(ro)
        if ro + 4 + 4 * count <= o + ln:
            dw.room_order = list(struct.unpack_from(f"<{count}I", r.d, ro + 4))


def _tpag(r: _R, dw: DataWin, o: int, ln: int) -> None:
    for p in r.ptr_list(o):
        v = struct.unpack_from("<10Hh", r.d, p)
        dw.tpag[p] = TexPage(*v)


def _txtr(r: _R, dw: DataWin, o: int, ln: int) -> None:
    ptrs = r.ptr_list(o)
    sizes = _entry_sizes(ptrs, o + ln)
    # el tamaño de la entrada dice la versión: 8 (1.x), 12 (2.x), 16 (2022.3), 28 (2022.9+: ancho, alto, índice)
    size = min(sizes[:-1]) if len(sizes) > 1 else (28 if ln >= 4 + 4 * len(ptrs) + 28 * len(ptrs) else 12)
    if size not in (8, 12, 16, 28):
        size = min((s for s in (28, 16, 12, 8) if s <= size), default=8)
    for i, p in enumerate(ptrs):
        data_ptr = r.u32(p + size - 4)
        w = h = None
        index_in_group = 0
        if size >= 28:
            w, h, index_in_group = r.u32(p + 12), r.u32(p + 16), r.u32(p + 20)
        tex = Texture(i, data_ptr, w, h)
        tex.external = None if data_ptr else f"#{index_in_group}"  # se completa con TGIN
        dw.textures.append(tex)


def _tgin(r: _R, dw: DataWin, o: int, ln: int) -> None:
    """Grupos de texturas: dicen en qué archivo .yytex está cada textura externa."""
    version = r.u32(o)
    if version > 16:
        return
    for g in r.ptr_list(o + 4):
        name = r.string(g)
        directory = r.string(g + 4)
        ext = r.string(g + 8)
        load_type = r.u32(g + 12)
        if name is None or ext is None or load_type > 8:
            return  # formato viejo (sin texturas externas)
        try:
            pages = r.ptr_list(r.u32(g + 16), 4096)
        except GmError:
            continue
        for k, page in enumerate(pages):
            if page < len(dw.textures):
                tex = dw.textures[page]
                if tex.ptr == 0:
                    idx = tex.external[1:] if tex.external and tex.external.startswith("#") else str(k)
                    folder = (directory or "").strip("/\\")
                    tex.external = f"{folder}/{name}_{idx}{ext}" if folder else f"{name}_{idx}{ext}"


def _sprt(r: _R, dw: DataWin, o: int, ln: int) -> None:
    tp = dw.tpag
    for p in r.ptr_list(o):
        if p == 0:
            continue
        name = r.string(p) or f"sprite_{len(dw.sprites)}"
        w, h = r.u32(p + 4), r.u32(p + 8)
        origin = (r.i32(p + 48), r.i32(p + 52))
        base = p + 56
        kind = "normal"
        speed = None
        frames: list[int] | None = None
        if r.i32(base) == -1:
            sver, stype = r.u32(base + 4), r.u32(base + 8)
            kind = {0: "normal", 1: "swf", 2: "spine", 3: "vector"}.get(stype, f"tipo {stype}")
            if sver >= 2:
                speed = round(r.f32(base + 12), 3)
            if stype == 0:
                # v1: lista en +12; v2: +20 (velocidad); v3: +24 (secuencia) o +28 (y nine-slice, 2.3.2+).
                # Una lista vacía también "se lee bien" en el lugar equivocado: se prefiere la que tiene cuadros.
                cands = {1: [12], 2: [20], 3: [28, 24]}.get(sver, []) + [28, 24, 32, 20, 12]
                for off in dict.fromkeys(cands):
                    got = _frames_at(r, base + off, tp)
                    if got:
                        frames = got
                        break
                    if got is not None and frames is None:
                        frames = got
        else:
            frames = _frames_at(r, base, tp)
        if frames is None:
            frames = []
            if kind == "normal":
                dw.warnings.append(f"No se pudieron leer los cuadros del sprite {name}")
        dw.sprites.append(Sprite(name, w, h, origin, frames, kind, speed))


def _frames_at(r: _R, o: int, tp: dict[int, TexPage]) -> list[int] | None:
    if o + 4 > r.n:
        return None
    count = r.u32(o)
    if count > 4096 or o + 4 + 4 * count > r.n:
        return None
    ptrs = list(struct.unpack_from(f"<{count}I", r.d, o + 4)) if count else []
    if all(p in tp for p in ptrs):
        return ptrs
    return None


def _bgnd(r: _R, dw: DataWin, o: int, ln: int) -> None:
    gms2 = dw.info.get("major", 1) >= 2
    for p in r.ptr_list(o):
        name = r.string(p) or f"background_{len(dw.backgrounds)}"
        tex = r.u32(p + 16)
        bg = Background(name, tex if tex in dw.tpag else None)
        if gms2:
            tw, th = r.u32(p + 24), r.u32(p + 28)
            if 0 < tw <= 4096 and 0 < th <= 4096:
                bg.tile = (tw, th)
                _tile_layout(r, p, bg, dw.tpag.get(tex))
        dw.backgrounds.append(bg)


def _tile_layout(r: _R, p: int, bg: Background, page: TexPage | None) -> None:
    """Dónde está cada tile en la textura. 2024.x agregó dos campos después del tamaño del tile, así que se
    prueban las dos disposiciones y se elige la que coincide con el ancho de la imagen."""
    tw, th = bg.tile  # type: ignore[misc]
    layouts = [(32, 36, 40, 48), (40, 44, 48, 56)]  # (borde x, borde y, columnas, cantidad)
    if page is not None and page.bw:
        layouts.sort(key=lambda lo: r.u32(p + lo[2]) * (tw + 2 * r.u32(p + lo[0])) != page.bw)
    bx, by, cols, count = (r.u32(p + o) for o in layouts[0])
    if bx < 64 and by < 64 and 0 < cols < 4096:
        bg.border, bg.columns, bg.count = (bx, by), cols, count


def _font(r: _R, dw: DataWin, o: int, ln: int) -> None:
    for p in r.ptr_list(o):
        name = r.string(p) or f"font_{len(dw.fonts)}"
        size = r.u32(p + 8)
        tex = r.u32(p + 28)
        dw.fonts.append(Font(name, r.string(p + 4), float(size) if size < 10000 else round(-r.f32(p + 8), 2),
                             tex if tex in dw.tpag else None))


def _agrp(r: _R, dw: DataWin, o: int, ln: int) -> None:
    dw.audio_groups = [r.string(p) or f"audiogroup{i}" for i, p in enumerate(r.ptr_list(o))]


def _sond(r: _R, dw: DataWin, o: int, ln: int) -> None:
    for p in r.ptr_list(o):
        name = r.string(p) or f"sound_{len(dw.sounds)}"
        group, audio = 0, -1
        if dw.info.get("bytecode", 0) >= 14:
            group, audio = r.i32(p + 28), r.i32(p + 32)
        else:
            audio = r.i32(p + 32)
        vol = r.f32(p + 20)
        dw.sounds.append(Sound(name, r.string(p + 12), max(group, 0), audio,
                               round(vol, 3) if 0 <= vol <= 10 else None))


def _audo(r: _R, dw: DataWin, o: int, ln: int) -> None:
    dw.audio = [(p + 4, r.u32(p)) for p in r.ptr_list(o)]


def _room(r: _R, dw: DataWin, o: int, ln: int) -> None:
    for p in r.ptr_list(o):
        dw.rooms.append(Room(r.string(p) or f"room_{len(dw.rooms)}", r.string(p + 4), r.u32(p + 8), r.u32(p + 12), p))


def _objt(r: _R, dw: DataWin, o: int, ln: int) -> None:
    ptrs = r.ptr_list(o)
    # nombre, sprite, visible, [managed (2022.5+)], sólido, profundidad, persistente, padre (-100 = ninguno), máscara…
    # Si está `managed`, el padre va 4 bytes más adelante: se elige el lugar donde todos los padres son válidos.
    def valid(off: int) -> int:
        ok = 0
        for p in ptrs:
            v = r.i32(p + off)
            ok += v == -100 or 0 <= v < len(ptrs)
        return ok
    off = 28 if valid(28) >= valid(24) else 24
    for p in ptrs:
        parent = r.i32(p + off)
        dw.objects.append(GameObject(r.string(p) or f"object_{len(dw.objects)}", r.i32(p + 4), r.u32(p + 8) != 0,
                                     r.u32(p + off - 4) == 1, parent if 0 <= parent < len(ptrs) else -100))


def _scpt(r: _R, dw: DataWin, o: int, ln: int) -> None:
    dw.scripts = [r.string(p) or "" for p in r.ptr_list(o)]


def _code(r: _R, dw: DataWin, o: int, ln: int) -> None:
    dw.code_entries = r.u32(o) if ln >= 4 else 0


def _strg(r: _R, dw: DataWin, o: int, ln: int) -> None:
    dw.strings = r.u32(o) if ln >= 4 else 0


def _guess_version(dw: DataWin) -> str:
    """Versión aproximada: GEN8 dice "2.0" desde hace años, así que se deduce por los chunks que hay."""
    c = dw.chunks
    bc = dw.info.get("bytecode", 0)
    tex_entry = None
    if "TXTR" in c and len(dw.textures) > 1:
        tex_entry = dw.textures[1].width is not None
    if "UILR" in c:
        return "2024.13+"
    if "PSEM" in c or "PSYS" in c:
        return "2023.2+"
    if tex_entry:
        return "2022.9+"
    if "FEAT" in c or "FEDS" in c:
        return "2022.8+"
    if "SEQN" in c or "TAGS" in c:
        return "2.3+"
    if dw.info.get("major", 1) >= 2:
        return "2.x"
    if bc >= 14:
        return "Studio 1.4"
    return f"Studio 1.x (bytecode {bc})" if bc else "?"


# ------------------------------------------------------------------ rooms
TILE_INDEX = 0x7FFFF  # el resto son banderas: espejo (bit 28), vuelta (29), rotación (30)
LAYER_TYPES = {1: "background", 2: "instances", 3: "assets", 4: "tiles", 5: "path", 6: "effect"}


def gm_color(v: int) -> list[int]:
    """Color de GameMaker (0xAABBGGRR) → [r, g, b, a]."""
    return [v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF, (v >> 24) & 0xFF]


def _instance_size(r: _R, dw: DataWin) -> int:
    """Tamaño de cada instancia de una room (36, 40 o 48 bytes según la versión): se mide en alguna room con varias."""
    size = dw.info.get("instance_size")
    if size:
        return size
    size = 48 if dw.info.get("bytecode", 0) >= 16 else 36
    for room in dw.rooms:
        try:
            ptrs = r.ptr_list(r.u32(room.ptr + 48))
        except (GmError, struct.error):
            continue
        diffs = [b - a for a, b in zip(ptrs, ptrs[1:]) if 0 < b - a <= 64]
        if diffs:
            size = min(diffs)
            break
    dw.info["instance_size"] = size
    return size


def _tiles_ok(vals: list[int], count: int) -> bool:
    limit = max(count, 1)
    return all(v == 0 or v & 0x80000000 or ((v & TILE_INDEX) < limit and not v & 0x0FF80000) for v in vals)


def _tiles_rle(r: _R, o: int, n: int, limit: int) -> list[int] | None:
    """Tiles comprimidos (2024.2+): un byte con la cuenta y después los valores.
    Con el bit alto: el valor siguiente se repite (cuenta & 0x7F) + 1 veces; sin él: siguen `cuenta` valores."""
    out: list[int] = []
    p = o
    while len(out) < n:
        if p >= limit:
            return None
        op = r.d[p]
        p += 1
        if op & 0x80:
            if p + 4 > limit:
                return None
            out.extend([r.u32(p)] * ((op & 0x7F) + 1))
            p += 4
        else:
            if op == 0 or p + 4 * op > limit:
                return None
            out.extend(struct.unpack_from(f"<{op}I", r.d, p))
            p += 4 * op
    return out if len(out) == n else None


def read_tiles(r: _R, dw: DataWin, o: int, n: int, count: int, limit: int) -> list[int]:
    """Tiles de una capa: sin comprimir (hasta 2024.1) o comprimidos (2024.2+). No hay una marca que lo diga,
    así que se prueban las dos lecturas y se queda la que da tiles válidos para el tileset."""
    raw = list(struct.unpack_from(f"<{n}I", r.d, o)) if n and o + 4 * n <= limit else ([] if not n else None)
    rle = _tiles_rle(r, o, n, limit) if n else []
    ok_raw = raw is not None and _tiles_ok(raw, count)
    ok_rle = rle is not None and _tiles_ok(rle, count)
    if ok_rle and (not ok_raw or dw.info.get("version_guess", "").startswith("2024")):
        vals = rle
    elif ok_raw:
        vals = raw
    else:
        vals = rle if rle is not None else raw
        if vals is None:
            raise GmError("no se pudieron leer los tiles de una capa")
    return [0 if v & 0x80000000 else v for v in vals]  # type: ignore[union-attr]


def parse_room(r: _R, dw: DataWin, room: Room) -> dict:
    p = room.ptr
    limit = sum(dw.chunks["ROOM"])
    sprites = dw.sprites
    objects = dw.objects
    warnings: list[str] = []

    def sprite_name(i: int) -> str | None:
        return sprites[i].name if 0 <= i < len(sprites) else None

    out: dict = {
        "name": room.name, "caption": room.caption or None, "width": room.width, "height": room.height,
        "speed": r.u32(p + 16), "persistent": r.u32(p + 20) != 0,
        "color": gm_color(r.u32(p + 24)) if r.u32(p + 28) else None,
        "creation_code": r.i32(p + 32) >= 0, "views": [], "layers": [], "instances": [], "warnings": warnings,
    }
    out["views_enabled"] = bool(r.u32(p + 36) & 1)
    for v in r.ptr_list(r.u32(p + 44), 64):
        if r.u32(v):
            out["views"].append({"x": r.i32(v + 4), "y": r.i32(v + 8), "w": r.i32(v + 12), "h": r.i32(v + 16),
                                 "port": [r.i32(v + 20), r.i32(v + 24), r.i32(v + 28), r.i32(v + 32)]})

    # instancias
    size = _instance_size(r, dw)
    for q in r.ptr_list(r.u32(p + 48)):
        x, y, obj, iid, cc = r.i32(q), r.i32(q + 4), r.i32(q + 8), r.u32(q + 12), r.i32(q + 16)
        sx, sy = r.f32(q + 20), r.f32(q + 24)
        o = q + 28
        frame, speed = 0, 1.0
        if size >= 44:
            speed, frame = r.f32(o), r.i32(o + 4)
            o += 8
        color, rot = r.u32(o), r.f32(o + 4)
        pre = r.i32(o + 8) if size in (40, 48) else -1
        ob = objects[obj] if 0 <= obj < len(objects) else None
        out["instances"].append({
            "id": iid, "object": ob.name if ob else None, "sprite": sprite_name(ob.sprite) if ob else None,
            "visible": ob.visible if ob else True, "x": x, "y": y, "sx": _num(sx), "sy": _num(sy),
            "rot": _num(rot), "color": gm_color(color), "frame": frame, "speed": _num(speed),
            "creation_code": cc >= 0 or pre >= 0,
        })

    if dw.info.get("major", 1) >= 2:
        off = 60 if r.u32(p + 56) > 1 else 56  # 2024.13+ agregó la lista del orden de creación
        layers = r.ptr_list(r.u32(p + off + 32), 4096)
        effects = "FEDS" in dw.chunks  # 2022.1+: cada capa tiene efecto y propiedades
        for q in layers:
            try:
                out["layers"].append(_layer(r, dw, q, effects, limit, sprite_name))
            except (GmError, struct.error, IndexError) as exc:
                warnings.append(f"No se pudo leer una capa de la room {room.name}: {exc}")
    else:
        out["layers"] = _legacy_layers(r, dw, p, out["instances"], sprite_name)
    out["layers"].sort(key=lambda lay: -lay["depth"])  # se dibujan de mayor a menor profundidad
    return out


def _num(v: float) -> float:
    return round(v, 4) if v == v and abs(v) < 1e9 else 0.0


def _layer(r: _R, dw: DataWin, q: int, effects: bool, limit: int, sprite_name) -> dict:
    kind = r.u32(q + 8)
    lay = {"name": r.string(q) or "", "id": r.u32(q + 4), "type": LAYER_TYPES.get(kind, f"tipo {kind}"),
           "depth": r.i32(q + 12), "x": _num(r.f32(q + 16)), "y": _num(r.f32(q + 20)),
           "hspeed": _num(r.f32(q + 24)), "vspeed": _num(r.f32(q + 28)), "visible": r.u32(q + 32) != 0}
    d = q + 36
    if effects:
        d = q + 48 + 12 * min(r.u32(q + 44), 256)
    if kind == 1:  # fondo
        spr = r.i32(d + 8)
        lay.update(background={
            "visible": r.u32(d) != 0, "foreground": r.u32(d + 4) != 0, "sprite": sprite_name(spr),
            "htiled": r.u32(d + 12) != 0, "vtiled": r.u32(d + 16) != 0, "stretch": r.u32(d + 20) != 0,
            "color": gm_color(r.u32(d + 24)), "frame": int(_num(r.f32(d + 28))), "speed": _num(r.f32(d + 32)),
        })
    elif kind == 2:  # instancias
        n = r.u32(d)
        if n > 100000:
            raise GmError("lista de instancias inválida")
        lay["instances"] = list(struct.unpack_from(f"<{n}I", r.d, d + 4)) if n else []
    elif kind == 3:  # assets: tiles sueltos y sprites
        tiles = [_legacy_tile(r, t, sprite_name, None) for t in r.ptr_list(r.u32(d), 100000)]
        spr = []
        for s in r.ptr_list(r.u32(d + 4), 100000):
            spr.append({"name": r.string(s), "sprite": sprite_name(r.i32(s + 4)), "x": r.i32(s + 8), "y": r.i32(s + 12),
                        "sx": _num(r.f32(s + 16)), "sy": _num(r.f32(s + 20)), "color": gm_color(r.u32(s + 24)),
                        "frame": int(_num(r.f32(s + 36))), "rot": _num(r.f32(s + 40))})
        lay["assets"] = {"tiles": tiles, "sprites": spr}
    elif kind == 4:  # tiles
        bg_i, w, h = r.i32(d), r.u32(d + 4), r.u32(d + 8)
        if w * h > 4_000_000:
            raise GmError("capa de tiles demasiado grande")
        bg = dw.backgrounds[bg_i] if 0 <= bg_i < len(dw.backgrounds) else None
        data = read_tiles(r, dw, d + 12, w * h, bg.count if bg and bg.count else TILE_INDEX, limit)
        lay["tiles"] = {
            "tileset": bg.name if bg else None,
            "file": f"backgrounds/{bg.name}.png" if bg and bg.tpag is not None else None,
            "tile": list(bg.tile) if bg and bg.tile else None, "border": list(bg.border) if bg else [0, 0],
            "columns": bg.columns if bg else 0, "w": w, "h": h, "data": data,
        }
        if bg and bg.tile:  # dónde está el tile 0 en la imagen y cuánto se avanza por columna y fila
            (tw, th), (bx, by) = bg.tile, bg.border
            lay["tiles"].update({"origin": [bx, by], "step": [tw + 2 * bx, th + 2 * by]})
    return lay


def _legacy_tile(r: _R, t: int, sprite_name, bg_name) -> dict:
    """Tile suelto: en GMS2 (capa de assets) sale de un sprite; en GameMaker: Studio 1.x, de un fondo."""
    src = r.i32(t + 8)
    name = bg_name(src) if bg_name else sprite_name(src)
    file = None
    if name:
        file = f"backgrounds/{name}.png" if bg_name else f"sprites/{name}/0.png"
    return {"x": r.i32(t), "y": r.i32(t + 4), "source": name, "file": file,
            "sx": r.i32(t + 12), "sy": r.i32(t + 16), "w": r.i32(t + 20), "h": r.i32(t + 24),
            "depth": r.i32(t + 28), "scale": [_num(r.f32(t + 36)), _num(r.f32(t + 40))],
            "color": gm_color(r.u32(t + 44))}


def _legacy_layers(r: _R, dw: DataWin, p: int, instances: list[dict], sprite_name) -> list[dict]:
    """GameMaker: Studio 1.x no tiene capas: fondos, tiles con profundidad e instancias. Se arman capas
    equivalentes para dibujarlas igual."""
    bgs = dw.backgrounds

    def bg_name(i: int) -> str | None:
        return bgs[i].name if 0 <= i < len(bgs) and bgs[i].tpag is not None else None

    layers: list[dict] = []
    for i, b in enumerate(r.ptr_list(r.u32(p + 40), 64)):
        if not r.u32(b):
            continue
        name = bg_name(r.i32(b + 8))
        fg = r.u32(b + 4) != 0
        layers.append({"name": f"background{i}", "id": i, "type": "background", "depth": -1_000_000 + i if fg else 1_000_000 - i,
                       "x": r.i32(b + 12), "y": r.i32(b + 16), "hspeed": r.i32(b + 28), "vspeed": r.i32(b + 32),
                       "visible": True, "background": {
                           "visible": True, "foreground": fg, "sprite": None, "image": f"backgrounds/{name}.png" if name else None,
                           "htiled": r.u32(b + 20) != 0, "vtiled": r.u32(b + 24) != 0, "stretch": r.u32(b + 36) != 0,
                           "color": [255, 255, 255, 255], "frame": 0, "speed": 0}})
    by_depth: dict[int, list[dict]] = {}
    for t in r.ptr_list(r.u32(p + 52), 1_000_000):
        tile = _legacy_tile(r, t, sprite_name, bg_name)
        by_depth.setdefault(tile["depth"], []).append(tile)
    for depth, tiles in by_depth.items():
        layers.append({"name": f"tiles {depth}", "id": depth, "type": "assets", "depth": depth, "x": 0, "y": 0,
                       "hspeed": 0, "vspeed": 0, "visible": True, "assets": {"tiles": tiles, "sprites": []}})
    layers.append({"name": "instances", "id": 0, "type": "instances", "depth": 0, "x": 0, "y": 0, "hspeed": 0,
                   "vspeed": 0, "visible": True, "instances": [i["id"] for i in instances]})
    return layers


# ------------------------------------------------------------------ texturas e imágenes
def decode_texture(blob) -> tuple[int, int, bytes]:
    """Imagen de una textura → (ancho, alto, píxeles RGBA)."""
    head = bytes(blob[:4])
    if head == b"\x89PNG":
        return decode_png(blob)
    if head == b"2zoq":
        w, h = struct.unpack_from("<HH", blob, 4)
        start = 8 if bytes(blob[8:11]) == b"BZh" else 12
        dec = bz2.BZ2Decompressor()
        raw = bytearray()
        pos = start
        while not dec.eof and pos < len(blob):
            raw += dec.decompress(bytes(blob[pos:pos + (1 << 20)]))
            pos += 1 << 20
        return decode_qoi(bytes(raw))
    if head == b"fioq":
        return decode_qoi(blob)
    raise GmError(f"formato de textura desconocido ({head!r})")


# campos con signo en complemento a dos, ya convertidos
_S2 = [v - 4 if v >= 2 else v for v in range(4)]
_S4 = [v - 16 if v >= 8 else v for v in range(16)]
_S5 = [v - 32 if v >= 16 else v for v in range(32)]


def decode_qoi(data) -> tuple[int, int, bytes]:
    """QOI a la GameMaker: cabecera "fioq", ancho, alto (16 bits), largo; los ops son los del borrador de 2021
    (repeticiones de 8 y 16 bits, diferencias de 8, 16 y 24 bits), pero las diferencias van en complemento a dos
    (no con sesgo, como en el borrador de 2021)."""
    if bytes(data[:4]) != b"fioq":
        raise GmError("textura QOI inválida")
    w, h, n = struct.unpack_from("<HHI", data, 4)
    p, end = 12, min(12 + n, len(data))
    total = w * h * 4
    out = bytearray(total)
    r = g = b = 0
    a = 255
    run = 0
    index = [(0, 0, 0, 0)] * 64
    o = 0
    while o < total:
        if run > 0:
            run -= 1
        elif p < end:
            b1 = data[p]
            p += 1
            if b1 < 0x40:  # índice
                r, g, b, a = index[b1]
            elif b1 < 0x60:  # repetición corta
                run = b1 & 0x1F
            elif b1 < 0x80:  # repetición larga
                run = (((b1 & 0x1F) << 8) | data[p]) + 32
                p += 1
            elif b1 < 0xC0:  # diferencia de 2 bits por canal (−2..1)
                r = (r + _S2[(b1 >> 4) & 3]) & 255
                g = (g + _S2[(b1 >> 2) & 3]) & 255
                b = (b + _S2[b1 & 3]) & 255
            elif b1 < 0xE0:  # diferencia de 16 bits: rojo 5, verde 4, azul 4
                b2 = data[p]
                p += 1
                r = (r + _S5[b1 & 0x1F]) & 255
                g = (g + _S4[b2 >> 4]) & 255
                b = (b + _S4[b2 & 15]) & 255
            elif b1 < 0xF0:  # diferencia de 24 bits, 5 por canal (con alfa)
                m = (b1 << 16) | (data[p] << 8) | data[p + 1]
                p += 2
                r = (r + _S5[(m >> 15) & 31]) & 255
                g = (g + _S5[(m >> 10) & 31]) & 255
                b = (b + _S5[(m >> 5) & 31]) & 255
                a = (a + _S5[m & 31]) & 255
            else:  # color explícito, canal por canal
                if b1 & 8:
                    r = data[p]
                    p += 1
                if b1 & 4:
                    g = data[p]
                    p += 1
                if b1 & 2:
                    b = data[p]
                    p += 1
                if b1 & 1:
                    a = data[p]
                    p += 1
            index[(r ^ g ^ b ^ a) & 63] = (r, g, b, a)
        out[o] = r
        out[o + 1] = g
        out[o + 2] = b
        out[o + 3] = a
        o += 4
    return w, h, bytes(out)


def encode_qoi(w: int, h: int, rgba: bytes) -> bytes:
    """Lo inverso de `decode_qoi` (para el juego de ejemplo y los tests)."""
    out = bytearray()
    index: list[tuple] = [(0, 0, 0, 0)] * 64
    prev = (0, 0, 0, 255)
    run = 0
    total = w * h

    def flush() -> None:
        nonlocal run
        if run <= 32:
            out.append(0x40 | (run - 1))
        else:
            n = run - 33
            out.extend((0x60 | (n >> 8), n & 0xFF))
        run = 0

    def sdiff(a: int, b: int) -> int:
        return ((a - b + 128) & 255) - 128

    for i in range(total):
        px = tuple(rgba[4 * i:4 * i + 4])
        if px == prev:
            run += 1
            if run == 0x2020 or i == total - 1:
                flush()
            continue
        if run:
            flush()
        h_ = (px[0] ^ px[1] ^ px[2] ^ px[3]) & 63
        if index[h_] == px:
            out.append(h_)
        else:
            index[h_] = px
            dr, dg, db, da = (sdiff(px[k], prev[k]) for k in range(4))
            if da == 0 and -2 <= dr <= 1 and -2 <= dg <= 1 and -2 <= db <= 1:
                out.append(0x80 | ((dr & 3) << 4) | ((dg & 3) << 2) | (db & 3))
            elif da == 0 and -16 <= dr <= 15 and -8 <= dg <= 7 and -8 <= db <= 7:
                out += bytes((0xC0 | (dr & 31), ((dg & 15) << 4) | (db & 15)))
            elif all(-16 <= d <= 15 for d in (dr, dg, db, da)):
                m = ((dr & 31) << 15) | ((dg & 31) << 10) | ((db & 31) << 5) | (da & 31)
                out += bytes((0xE0 | (m >> 16), (m >> 8) & 0xFF, m & 0xFF))
            else:
                mask = sum(bit for bit, k in ((8, 0), (4, 1), (2, 2), (1, 3)) if px[k] != prev[k])
                out.append(0xF0 | mask)
                out += bytes(px[k] for bit, k in ((8, 0), (4, 1), (2, 2), (1, 3)) if mask & bit)
        prev = px
    return b"fioq" + struct.pack("<HHI", w, h, len(out)) + bytes(out)


def encode_2zoq(w: int, h: int, rgba: bytes) -> bytes:
    """Textura como la guarda GameMaker 2022.5+: QOI comprimido con BZip2."""
    q = encode_qoi(w, h, rgba)
    return b"2zoq" + struct.pack("<HHI", w, h, len(q)) + bz2.compress(q)


def decode_png(data) -> tuple[int, int, bytes]:
    """PNG de 8 bits (RGBA, RGB, gris o con paleta), sin entrelazado → RGBA."""
    data = bytes(data[:]) if not isinstance(data, bytes) else data
    pos = 8
    w = h = depth = ctype = interlace = 0
    idat = bytearray()
    plte = b""
    trns = b""
    while pos + 8 <= len(data):
        ln = struct.unpack_from(">I", data, pos)[0]
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if depth != 8 or interlace or ctype not in (0, 2, 3, 4, 6):
        raise GmError("PNG con un formato que no se puede leer")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    rows = []
    prev = bytearray(stride)
    i = 0
    for _ in range(h):
        f = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a_ = line[x - bpp] if x >= bpp else 0
                b_ = prev[x]
                c_ = prev[x - bpp] if x >= bpp else 0
                pa, pb, pc = abs(b_ - c_), abs(a_ - c_), abs(a_ + b_ - 2 * c_)
                pr = a_ if pa <= pb and pa <= pc else (b_ if pb <= pc else c_)
                line[x] = (line[x] + pr) & 255
        rows.append(line)
        prev = line
    if ctype == 6:
        return w, h, b"".join(rows)
    out = bytearray(w * h * 4)
    o = 0
    for line in rows:
        for x in range(w):
            if ctype == 2:
                out[o:o + 4] = bytes((line[3 * x], line[3 * x + 1], line[3 * x + 2], 255))
            elif ctype == 0:
                v = line[x]
                out[o:o + 4] = bytes((v, v, v, 255))
            elif ctype == 4:
                v = line[2 * x]
                out[o:o + 4] = bytes((v, v, v, line[2 * x + 1]))
            else:
                k = line[x]
                rgb = plte[3 * k:3 * k + 3] or b"\0\0\0"
                out[o:o + 4] = rgb + bytes((trns[k] if k < len(trns) else 255,))
            o += 4
    return w, h, bytes(out)


def encode_png(w: int, h: int, rgba: bytes) -> bytes:
    stride = w * 4
    raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(h))

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def compose(page: TexPage, tex: tuple[int, int, bytes]) -> tuple[int, int, bytes]:
    """Arma la imagen completa de un recorte (el sprite entero, con su margen transparente)."""
    tw_, th_, px = tex
    bw, bh = max(page.bw, page.tx + page.tw, 1), max(page.bh, page.ty + page.th, 1)
    out = bytearray(bw * bh * 4)
    if page.tw == page.sw and page.th == page.sh:
        for y in range(page.sh):
            sy = page.sy + y
            if sy >= th_:
                break
            src = (sy * tw_ + page.sx) * 4
            n = min(page.sw, tw_ - page.sx) * 4
            dst = ((page.ty + y) * bw + page.tx) * 4
            out[dst:dst + n] = px[src:src + n]
    else:  # escalado (texturas reducidas): vecino más cercano
        for y in range(page.th):
            sy = page.sy + y * page.sh // max(page.th, 1)
            for x in range(page.tw):
                sx = page.sx + x * page.sw // max(page.tw, 1)
                if sx < tw_ and sy < th_:
                    s = (sy * tw_ + sx) * 4
                    d = ((page.ty + y) * bw + page.tx + x) * 4
                    out[d:d + 4] = px[s:s + 4]
    return bw, bh, bytes(out)


# ------------------------------------------------------------------ el juego entero
class GameMakerData:
    """El `data.win` de un juego más lo que hay a su alrededor (texturas externas, grupos de audio).

    `open_file(rel)` devuelve los bytes de otro archivo de la carpeta del juego, o None.
    """

    kind = "data.win"

    def __init__(self, data, path: str, open_file: Callable[[str], bytes | None], files: list[str]):
        self.data = data
        self.path = path
        self.dir = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        self.open_file = open_file
        self.files = files
        self.lower = {f.lower(): f for f in files}
        self.dw = parse(data, path)
        self._tex_cache: OrderedDict[int, tuple[int, int, bytes]] = OrderedDict()
        self._groups: dict[int, tuple[object, list[tuple[int, int]]] | None] = {}
        self.sprites = {s.name: s for s in self.dw.sprites}
        self.backgrounds = {b.name: b for b in self.dw.backgrounds if b.tpag is not None}
        self.fonts = {f.name: f for f in self.dw.fonts if f.tpag is not None}
        self.virtual: dict[str, tuple[str, object]] = {}
        self.external_audio: dict[str, str] = {}
        self._build()

    # --- lista de archivos que el visor ve
    def _build(self) -> None:
        v = self.virtual
        for s in self.dw.sprites:
            if s.frames:
                v[f"sprites/{s.name}/0.png"] = ("sprite", (s.name, 0))
        for b in self.backgrounds.values():
            v[f"backgrounds/{b.name}.png"] = ("tpag", b.tpag)
        for f in self.fonts.values():
            v[f"fonts/{f.name}.png"] = ("tpag", f.tpag)
        for t in self.dw.textures:
            v[f"textures/{t.index}.png"] = ("texture", t.index)
        for snd in self.dw.sounds:
            if snd.audio_id >= 0:
                entry = self._audio_entry(snd.group, snd.audio_id)
                if entry is None:
                    continue
                buf, (pos, ln) = entry
                ext = _audio_ext(bytes(buf[pos:pos + 4]))
                v[f"sounds/{snd.name}{ext}"] = ("audio", (snd.group, snd.audio_id))
            elif snd.file:
                real = self._find_loose(snd.file)
                if real:
                    self.external_audio[snd.name] = real

    def _find_loose(self, name: str) -> str | None:
        name = name.replace("\\", "/").lstrip("/")
        cands = [name, self.dir + name]
        if "." not in name.rsplit("/", 1)[-1]:
            cands += [c + ".ogg" for c in cands]
        for c in cands:
            hit = self.lower.get(c.lower())
            if hit:
                return hit
        base = name.rsplit("/", 1)[-1].lower()
        for f in self.files:  # en otra carpeta (mus/, snd/…)
            fb = f.rsplit("/", 1)[-1].lower()
            if fb == base or fb == base + ".ogg":
                return f
        return None

    def allows(self, rel: str) -> bool:
        if rel in self.virtual:
            return True
        if rel.startswith("sprites/") and rel.endswith(".png"):
            parts = rel[8:-4].rsplit("/", 1)
            if len(parts) == 2 and parts[1].isdigit():
                s = self.sprites.get(parts[0])
                return bool(s) and int(parts[1]) < len(s.frames)
        return False

    def read(self, rel: str) -> bytes:
        if rel.startswith("sprites/") and rel not in self.virtual and self.allows(rel):
            name, frame = rel[8:-4].rsplit("/", 1)
            kind, arg = "sprite", (name, int(frame))
        else:
            kind, arg = self.virtual[rel]
        if kind == "sprite":
            name, frame = arg  # type: ignore[misc]
            return encode_png(*self.frame(self.sprites[name].frames[frame]))
        if kind == "tpag":
            return encode_png(*self.frame(arg))  # type: ignore[arg-type]
        if kind == "texture":
            return encode_png(*self.texture(arg))  # type: ignore[arg-type]
        if kind == "audio":
            buf, (pos, ln) = self._audio_entry(*arg)  # type: ignore[misc]
            return bytes(buf[pos:pos + ln])
        raise KeyError(rel)

    # --- texturas
    def texture(self, index: int) -> tuple[int, int, bytes]:
        hit = self._tex_cache.get(index)
        if hit is not None:
            self._tex_cache.move_to_end(index)
            return hit
        tex = self.dw.textures[index]
        if tex.ptr:
            img = decode_texture(memoryview(self.data)[tex.ptr:])
        else:
            if not tex.external or tex.external.startswith("#"):
                raise GmError(f"no se sabe en qué archivo está la textura {index}")
            blob = self.open_file(self.dir + tex.external) or self.open_file(tex.external)
            if blob is None:
                raise GmError(f"falta la textura externa {tex.external}")
            img = decode_texture(blob)
        self._tex_cache[index] = img
        while len(self._tex_cache) > 6:
            self._tex_cache.popitem(last=False)
        return img

    def frame(self, tpag_ptr: int) -> tuple[int, int, bytes]:
        page = self.dw.tpag[tpag_ptr]
        return compose(page, self.texture(page.tex))

    # --- audio
    def _audio_entry(self, group: int, audio_id: int):
        if group == 0:
            if 0 <= audio_id < len(self.dw.audio):
                return self.data, self.dw.audio[audio_id]
            return None
        if group not in self._groups:
            self._groups[group] = None
            blob = self.open_file(f"{self.dir}audiogroup{group}.dat")
            if blob is not None:
                try:
                    r = _R(blob)
                    ch = read_chunks(r)
                    o = ch["AUDO"][0]
                    self._groups[group] = (blob, [(p + 4, r.u32(p)) for p in r.ptr_list(o)])
                except (GmError, KeyError, struct.error) as exc:
                    self.dw.warnings.append(f"No se pudo leer audiogroup{group}.dat: {exc}")
        g = self._groups[group]
        if g is None or not 0 <= audio_id < len(g[1]):
            return None
        return g[0], g[1][audio_id]

    # --- rooms
    @property
    def warnings(self) -> list[str]:
        return self.dw.warnings

    def room(self, name: str) -> dict | None:
        """Todo lo necesario para dibujar una room: capas, tiles, instancias, vistas."""
        rm = next((x for x in self.dw.rooms if x.name == name), None)
        if rm is None:
            return None
        return parse_room(_R(self.data), self.dw, rm)

    # --- resumen para el análisis
    def summary(self) -> dict:
        dw = self.dw
        info = dw.info
        room_names = [rm.name for rm in dw.rooms]
        obj_names = [ob.name for ob in dw.objects]
        sprite_names = [s.name for s in dw.sprites]
        scripts = [s for s in dw.scripts if s and not s.startswith("gml_")]
        events = self._object_events()
        return {
            "file": self.path,
            "name": info.get("display_name") or info.get("name"),
            "internal_name": info.get("name"),
            "bytecode": info.get("bytecode"),
            "version": _version_text(info),
            "version_guess": info.get("version_guess"),
            "yyc": info.get("yyc", False),
            "debug": info.get("debug"),
            "window": info.get("window"),
            "steam_app_id": info.get("steam_app_id") or None,
            "chunks": {k: v[1] for k, v in dw.chunks.items()},
            "counts": {
                "sprites": len(dw.sprites), "backgrounds": len(dw.backgrounds), "fonts": len(dw.fonts),
                "sounds": len(dw.sounds), "rooms": len(dw.rooms), "objects": len(dw.objects),
                "scripts": len(scripts), "code": dw.code_entries, "strings": dw.strings,
                "textures": len(dw.textures),
                "external_textures": sum(1 for t in dw.textures if not t.ptr),
            },
            "start_room": room_names[dw.room_order[0]] if dw.room_order and dw.room_order[0] < len(room_names) else None,
            "room_order": [room_names[i] for i in dw.room_order if i < len(room_names)],
            "rooms": [{"name": rm.name, "caption": rm.caption or None, "width": rm.width, "height": rm.height}
                      for rm in dw.rooms],
            "objects": [{"name": ob.name, "sprite": sprite_names[ob.sprite] if 0 <= ob.sprite < len(sprite_names) else None,
                         "visible": ob.visible, "events": events.get(ob.name, []),
                         "parent": obj_names[ob.parent] if 0 <= ob.parent < len(obj_names) else None,
                         "persistent": ob.persistent} for ob in dw.objects],
            "code_error": self.code_error if self.code is None and not info.get("yyc") else None,
            "scripts": scripts,
            "sprites": [{"name": s.name, "width": s.width, "height": s.height, "origin": list(s.origin),
                         "frames": len(s.frames), "kind": s.kind, "speed": s.speed,
                         "file": f"sprites/{s.name}/0.png" if s.frames else None} for s in dw.sprites],
            "backgrounds": [{"name": b.name, "tile": list(b.tile) if b.tile else None,
                             "file": f"backgrounds/{b.name}.png" if b.tpag is not None else None}
                            for b in dw.backgrounds],
            "fonts": [{"name": f.name, "display": f.display, "size": f.size,
                       "file": f"fonts/{f.name}.png" if f.tpag is not None else None} for f in dw.fonts],
            "sounds": [self._sound_out(s) for s in dw.sounds],
            "audio_groups": dw.audio_groups,
            "textures": [{"index": t.index, "width": t.width, "height": t.height, "external": t.external,
                          "file": f"textures/{t.index}.png"} for t in dw.textures],
        }

    # --- código
    @property
    def code(self):
        """El código del juego (bytecode reconstruido), o None si no se puede leer; el motivo queda en
        `code_error`."""
        if not hasattr(self, "_code"):
            from . import gmcode
            dw = self.dw
            assets = {"object": [o.name for o in dw.objects], "sprite": [s.name for s in dw.sprites],
                      "room": [r.name for r in dw.rooms], "sound": [s.name for s in dw.sounds],
                      "font": [f.name for f in dw.fonts], "background": [b.name for b in dw.backgrounds],
                      "script": list(dw.scripts)}
            self._code = None
            self.code_error = None
            try:
                self._code = gmcode.GameCode(_R(self.data), dw.chunks, int(dw.info.get("bytecode") or 0), assets)
            except gmcode.BytecodeError as exc:
                self.code_error = str(exc)
            except (struct.error, IndexError, ValueError) as exc:
                self.code_error = f"no se pudo leer el bytecode: {exc}"
        return self._code

    def code_list(self) -> list[dict]:
        return self.code.entries() if self.code else []

    def code_text(self, name: str) -> dict | None:
        return self.code.get(name) if self.code else None

    def code_tree(self, name: str):
        """El código de una entrada como árbol de GML, con cada sentencia en la línea del texto que se muestra."""
        return self.code.tree(name) if self.code else None

    def _object_events(self) -> dict[str, list[str]]:
        events: dict[str, list[str]] = {}
        for e in self.code_list():
            if e["kind"] == "object":
                events.setdefault(e["owner"], []).append(e["event"])
        return events

    def _sound_out(self, s: Sound) -> dict:
        file = None
        if s.audio_id >= 0:
            file = next((k for k, (kind, arg) in self.virtual.items()
                         if kind == "audio" and arg == (s.group, s.audio_id) and k.startswith(f"sounds/{s.name}.")), None)
        else:
            file = self.external_audio.get(s.name)
        group = self.dw.audio_groups[s.group] if s.group < len(self.dw.audio_groups) else str(s.group)
        return {"name": s.name, "file": file, "source": s.file, "group": group,
                "embedded": s.audio_id >= 0, "volume": s.volume}


def _audio_ext(head: bytes) -> str:
    if head.startswith(b"RIFF"):
        return ".wav"
    if head.startswith(b"OggS"):
        return ".ogg"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return ".mp3"
    return ".wav"


def _version_text(info: dict) -> str:
    bc = info.get("bytecode")
    guess = info.get("version_guess") or "?"
    if guess.startswith("Studio"):
        return f"GameMaker: {guess}"
    return f"GameMaker {guess}" + (f" (bytecode {bc})" if bc else "")
