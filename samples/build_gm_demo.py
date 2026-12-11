"""Genera samples/gm_demo/: un juego compilado de GameMaker (VM) mínimo, para tests y capturas.

No hace falta GameMaker: el `data.win` se escribe acá, con la misma estructura que el de GameMaker 2022.9+
(texturas QOI+BZip2, una textura externa en `data/tex/*.yytex`, una en PNG, un grupo de audio aparte y un
sonido como archivo suelto). Los gráficos son los de `pixelart.py`.

    python samples/build_gm_demo.py
"""

from __future__ import annotations

import shutil
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "core"))

import gm_compile  # noqa: E402
import gm_demo_code  # noqa: E402
import pixelart as art  # noqa: E402
from rmview.gmwin import encode_2zoq  # noqa: E402

OUT = HERE / "gm_demo"
WAV_A = HERE / "rm_demo" / "audio" / "se" / "Chest.wav"
WAV_B = HERE / "rm_demo" / "audio" / "bgm" / "Pueblo.wav"


# ------------------------------------------------------------------ escritor
class Writer:
    """Arma el archivo con referencias simbólicas (cadenas, entradas) que se resuelven al final."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.labels: dict[object, int] = {}
        self.fix: list[tuple[int, object]] = []
        self.strings: dict[str, None] = {}

    def u8(self, v: int) -> None:
        self.buf += struct.pack("<B", v)

    def u16(self, v: int) -> None:
        self.buf += struct.pack("<H", v)

    def i16(self, v: int) -> None:
        self.buf += struct.pack("<h", v)

    def u32(self, v: int) -> None:
        self.buf += struct.pack("<I", v)

    def i32(self, v: int) -> None:
        self.buf += struct.pack("<i", v)

    def f32(self, v: float) -> None:
        self.buf += struct.pack("<f", v)

    def u64(self, v: int) -> None:
        self.buf += struct.pack("<Q", v)

    def ref(self, label: object) -> None:
        self.fix.append((len(self.buf), label))
        self.u32(0)

    def s(self, text: str) -> None:
        self.strings.setdefault(text, None)
        self.ref(("str", text))

    def mark(self, label: object) -> None:
        self.labels[label] = len(self.buf)

    def ptr_list(self, labels: list[object]) -> None:
        self.u32(len(labels))
        for lb in labels:
            self.ref(lb)

    def align(self, n: int) -> None:
        while len(self.buf) % n:
            self.buf.append(0)

    def chunk(self, name: str):
        w = self

        class _C:
            def __enter__(self_inner):
                w.buf += name.encode()
                self_inner.at = len(w.buf)
                w.u32(0)

            def __exit__(self_inner, *a):
                struct.pack_into("<I", w.buf, self_inner.at, len(w.buf) - self_inner.at - 4)

        return _C()

    def finish(self) -> bytes:
        for pos, label in self.fix:
            struct.pack_into("<I", self.buf, pos, self.labels[label])
        struct.pack_into("<I", self.buf, 4, len(self.buf) - 8)
        return bytes(self.buf)


# ------------------------------------------------------------------ gráficos
def crop(img: art.Img, x: int, y: int, w: int, h: int) -> art.Img:
    out = art.Img(w, h)
    for yy in range(h):
        i = ((y + yy) * img.w + x) * 4
        out.px[yy * w * 4:(yy + 1) * w * 4] = img.px[i:i + w * 4]
    return out


def chest(open_: bool) -> art.Img:
    img = art.Img(32, 32)
    wood, dark, gold = art.hexc("#9a5b2a"), art.hexc("#5e3416"), art.hexc("#f4d35e")
    img.rect(4, 12, 24, 16, wood)
    img.rect(4, 26, 24, 2, dark)
    if open_:
        img.rect(4, 4, 24, 6, dark)
        img.rect(8, 10, 16, 4, gold)
    else:
        img.rect(4, 8, 24, 6, shade_(wood))
        img.rect(14, 12, 4, 5, gold)
    return img


def shade_(c: tuple) -> tuple:
    return art.shade(c, 0.85)


def font_sheet() -> art.Img:
    """Una "fuente" de 8×8 en bloques (alcanza para ver que la textura se lee)."""
    img = art.Img(64, 16)
    for i in range(16):
        x, y = (i % 8) * 8, (i // 8) * 8
        img.rect(x + 1, y + 1, 6, 6, art.hexc("#f7f7f7"))
        img.rect(x + 2 + (i % 3), y + 2 + (i % 2), 2, 2, (0, 0, 0, 0))
    return img


class Atlas:
    """Varias imágenes en una textura (en filas)."""

    def __init__(self, w: int, h: int) -> None:
        self.img = art.Img(w, h)
        self.x = self.y = self.row = 0
        self.items: list[tuple[int, int, int, int]] = []

    def add(self, im: art.Img) -> tuple[int, int, int, int]:
        if self.x + im.w > self.img.w:
            self.x, self.y, self.row = 0, self.y + self.row + 2, 0
        pos = (self.x, self.y, im.w, im.h)
        for yy in range(im.h):
            i = (self.y + yy) * self.img.w * 4 + self.x * 4
            self.img.px[i:i + im.w * 4] = im.px[yy * im.w * 4:(yy + 1) * im.w * 4]
        self.x += im.w + 2
        self.row = max(self.row, im.h)
        return pos


# ------------------------------------------------------------------ rooms
# Capas de tiles con los mapas de pixelart.py (el tile 0, "vacio", es el vacío de GameMaker).
# rm_pueblo guarda los tiles comprimidos (como 2024.2+) y rm_bosque sin comprimir, para probar las dos lecturas.
MIRROR = 1 << 28

def _room_code_index(room: str) -> int:
    """Índice en CODE del código de creación de la room: CODE trae los scripts (cada uno seguido de sus funciones),
    los eventos y los códigos de las rooms, en ese orden (ver `gm_compile.Program`)."""
    if room not in gm_demo_code.ROOMS:
        return -1
    scripts = sum(1 + src.count("function ") for src in gm_demo_code.SCRIPTS.values())
    return scripts + len(gm_demo_code.EVENTS) + list(gm_demo_code.ROOMS).index(room)


ROOMS: dict[str, dict] = {
    "rm_pueblo": {
        "map": "Pueblo", "compressed": True, "color": None,
        "instances": [  # (id, objeto, x, y, escala x, escala y, rotación, cuadro), en orden de creación
            (100004, "obj_control", 16, 16, 1.0, 1.0, 0.0, 0),  # primero: inicializa las variables globales
            (100001, "obj_jugador", 320, 400, 1.0, 1.0, 0.0, 0),
            (100002, "obj_mara", 208, 240, -1.0, 1.0, 0.0, 0),
            (100003, "obj_cofre", 432, 256, 1.0, 1.0, 0.0, 1),
            (100005, "obj_pared", 0, 448, 20.0, 1.0, 0.0, 0),
        ],
        "deco": [("spr_cofre", 64, 64, 2.0, 2.0, 1)],
        "view": (0, 0, 320, 240),
    },
    "rm_bosque": {
        "map": "Bosque", "compressed": False, "color": 0xFF1E3B1A,
        "instances": [(100010, "obj_jugador", 96, 224, 1.0, 1.0, 90.0, 2)],
        "deco": [],
        "view": None,
    },
    "rm_final": {"map": None, "compressed": False, "color": 0xFF000000, "instances": [], "deco": [], "view": None,
                 "background_sprite": 2},
}


def tile_layers(name: str) -> list[list[int]]:
    out = []
    for layer in art.map_layers(name):
        vals = [art.ID[c] if c else 0 for row in layer for c in row]
        out.append(vals)
    # un cartel espejado, para probar las banderas de los tiles
    for i, v in enumerate(out[1]):
        if v == art.ID["cartel"]:
            out[1][i] = v | MIRROR
            break
    return out


def rle(vals: list[int]) -> bytes:
    """Tiles comprimidos como GameMaker 2024.2+: repeticiones con el bit alto, el resto tal cual."""
    out = bytearray()
    i = 0
    while i < len(vals):
        j = i
        while j < len(vals) and vals[j] == vals[i] and j - i < 128:
            j += 1
        if j - i >= 2:
            out.append(0x80 | (j - i - 1))
            out += struct.pack("<I", vals[i])
            i = j
            continue
        lits = []
        k = i
        while k < len(vals) and len(lits) < 127 and not (k + 1 < len(vals) and vals[k] == vals[k + 1]):
            lits.append(vals[k])
            k += 1
        out.append(len(lits))
        out += struct.pack(f"<{len(lits)}I", *lits)
        i = k
    return bytes(out)


def layer_head(w: "Writer", name: str, lid: int, kind: int, depth: int) -> None:
    w.s(name)
    w.u32(lid)
    w.u32(kind)
    w.i32(depth)
    for _ in range(4):  # desplazamiento y velocidad
        w.f32(0.0)
    w.u32(1)  # visible
    w.u32(1)  # efecto activado
    w.u32(0)  # tipo de efecto (ninguno)
    w.u32(0)  # propiedades del efecto


def write_room(w: "Writer", name: str, caption: str, rw: int, rh: int, spec: dict, objects: list[str]) -> None:
    R = ("room", name)
    w.mark(R)
    w.s(name)
    w.s(caption)
    w.u32(rw)
    w.u32(rh)
    w.u32(30)  # velocidad
    w.u32(0)  # persistente
    w.u32(spec["color"] or 0)
    w.u32(1 if spec["color"] is not None else 0)
    w.i32(_room_code_index(name))  # código de creación (índice en CODE), -1 = ninguno
    w.u32(1 if spec["view"] else 0)  # banderas: vistas activadas
    for k in ("bgs", "views", "objs", "tiles"):
        w.ref(R + (k,))
    w.u32(0)  # mundo físico
    for _ in range(4):
        w.u32(0)
    w.f32(0.0)
    w.f32(10.0)
    w.f32(0.1)
    w.ref(R + ("layers",))
    w.ref(R + ("seqs",))

    w.mark(R + ("bgs",))
    w.u32(0)
    w.mark(R + ("tiles",))
    w.u32(0)
    w.mark(R + ("seqs",))
    w.u32(0)
    w.mark(R + ("views",))
    w.ptr_list([R + ("view",)] if spec["view"] else [])
    if spec["view"]:
        w.mark(R + ("view",))
        x, y, vw, vh = spec["view"]
        for v in (1, x, y, vw, vh, 0, 0, vw * 2, vh * 2, 32, 32, -1, -1, -1):
            w.i32(v)
    insts = spec["instances"]
    w.mark(R + ("objs",))
    w.ptr_list([R + ("inst", i[0]) for i in insts])
    for iid, obj, x, y, sx, sy, rot, frame in insts:
        w.mark(R + ("inst", iid))
        w.i32(x)
        w.i32(y)
        w.i32(objects.index(obj))
        w.u32(iid)
        w.i32(-1)  # código de creación
        w.f32(sx)
        w.f32(sy)
        w.f32(1.0)  # velocidad de la imagen
        w.i32(frame)
        w.u32(0xFFFFFFFF)  # color
        w.f32(rot)
        w.i32(-1)  # código previo a la creación

    layers: list[tuple] = [("Fondo", 1, 1000)]
    tl = tile_layers(spec["map"]) if spec["map"] else []
    for i, _ in enumerate(tl):
        layers.append((("Suelo", "Objetos", "Encima")[i], 4, 500 - 100 * i if i < 2 else -100))
    layers.append(("Deco", 3, 250))
    layers.append(("Instancias", 2, 0))
    w.mark(R + ("layers",))
    w.ptr_list([R + ("layer", n) for n, *_ in layers])
    for lid, (lname, kind, depth) in enumerate(layers):
        w.mark(R + ("layer", lname))
        layer_head(w, lname, lid, kind, depth)
        if kind == 1:
            w.u32(1)  # visible
            w.u32(0)  # primer plano
            w.i32(spec.get("background_sprite", -1))
            w.u32(1)  # repetido en x
            w.u32(1)  # repetido en y
            w.u32(0)  # estirado
            w.u32(0xFFFFFFFF if spec.get("background_sprite") is not None else (spec["color"] or 0xFF000000))
            w.f32(0.0)
            w.f32(15.0)
            w.u32(0)
        elif kind == 4:
            vals = tl[("Suelo", "Objetos", "Encima").index(lname)]
            w.i32(0)  # tileset 0: ts_campo
            w.u32(art.W)
            w.u32(art.H)
            if spec["compressed"]:
                w.buf += rle(vals)
                w.align(4)
            else:
                for v in vals:
                    w.u32(v)
        elif kind == 3:
            for k in ("ltiles", "sprites", "seq", "nine", "part"):
                w.ref(R + (k,))
            w.mark(R + ("ltiles",))
            w.u32(0)
            for k in ("seq", "nine", "part"):
                w.mark(R + (k,))
                w.u32(0)
            w.mark(R + ("sprites",))
            w.ptr_list([R + ("asp", i) for i in range(len(spec["deco"]))])
            for i, (spr, x, y, sx, sy, frame) in enumerate(spec["deco"]):
                w.mark(R + ("asp", i))
                w.s(f"graphic_{i}")
                w.i32(["spr_leo_abajo", "spr_mara", "spr_cofre"].index(spr))
                w.i32(x)
                w.i32(y)
                w.f32(sx)
                w.f32(sy)
                w.u32(0xFFFFFFFF)
                w.f32(1.0)
                w.u32(0)
                w.f32(float(frame))
                w.f32(0.0)
        elif kind == 2:
            w.u32(len(insts))
            for i in insts:
                w.u32(i[0])


# ------------------------------------------------------------------ juego
def build() -> dict[str, bytes]:
    leo, mara = art.character("Leo"), art.character("Mara")
    walk = [crop(leo, c * 32, 0, 32, 48) for c in range(4)]  # caminar hacia abajo
    tiles = art.tileset()  # 256×128

    tex0 = Atlas(256, 128)  # QOI+BZip2 dentro del data.win
    tex1 = Atlas(256, 128)  # externa: data/tex/mundo_0.yytex
    tex2 = Atlas(128, 64)  # PNG dentro del data.win
    pages: list[tuple[str, int, tuple[int, int, int, int], tuple[int, int], tuple[int, int]]] = []

    def page(name: str, atlas_i: int, atlas: Atlas, im: art.Img, bound: tuple[int, int] | None = None,
             trim: tuple[int, int] = (0, 0)) -> str:
        pos = atlas.add(im)
        pages.append((name, atlas_i, pos, trim, bound or (im.w, im.h)))
        return name

    frames_leo = [page(f"leo{i}", 0, tex0, im) for i, im in enumerate(walk)]
    frame_mara = page("mara0", 0, tex0, crop(mara, 0, 0, 32, 48))
    page_tiles = page("tiles", 1, tex1, tiles)
    # el cofre se guarda recortado (sin el margen vacío de arriba), como hace GameMaker
    c_closed, c_open = chest(False), chest(True)
    page_closed = page("cofre0", 2, tex2, crop(c_closed, 4, 8, 24, 20), (32, 32), (4, 8))
    page_open = page("cofre1", 2, tex2, crop(c_open, 4, 4, 24, 24), (32, 32), (4, 4))
    page_font = page("fuente", 2, tex2, font_sheet())

    w = Writer()
    w.buf += b"FORM"
    w.u32(0)

    rooms = [("rm_bosque", "Bosque", 640, 480), ("rm_pueblo", "Pueblo", 640, 480), ("rm_final", "", 320, 240)]
    with w.chunk("GEN8"):
        w.u8(0)
        w.u8(17)
        w.u16(0)
        w.s("Aventura")  # nombre del archivo
        w.s("Default")
        w.u32(100100)
        w.u32(10000000)
        w.u32(42)  # id del juego
        w.buf += bytes(16)
        w.s("Aventura")
        for v in (2, 0, 0, 0):
            w.u32(v)
        w.u32(640)
        w.u32(480)
        w.u32(0)
        w.buf += bytes(16)
        w.u32(0)
        w.u64(0)
        w.s("Aventura en el Bosque")
        w.u64(0)
        w.u64(0)
        w.i32(0)
        w.u32(6502)
        order = [1, 0, 2]  # empieza en el pueblo
        w.u32(len(order))
        for i in order:
            w.u32(i)
        w.f32(60.0)
        w.u32(0)
        w.buf += bytes(16)

    sounds = [("snd_cofre", "wav", "snd_cofre.wav", 0, 0), ("mus_pueblo", "wav", "mus_pueblo.wav", 1, 0),
              ("mus_bosque", "wav", "mus/bosque.wav", 0, -1)]
    with w.chunk("SOND"):
        w.ptr_list([("snd", n) for n, *_ in sounds])
        for name, typ, file, group, audio in sounds:
            w.mark(("snd", name))
            w.s(name)
            w.u32(0x64 | (1 if audio >= 0 else 0))
            w.s("." + typ)
            w.s(file)
            w.u32(0)
            w.f32(0.8)
            w.f32(1.0)
            w.i32(group)
            w.i32(audio)

    with w.chunk("AGRP"):
        w.ptr_list([("agrp", 0), ("agrp", 1)])
        for i, n in enumerate(("audiogroup_default", "audiogroup_musica")):
            w.mark(("agrp", i))
            w.s(n)

    sprites = [("spr_leo_abajo", 32, 48, (16, 47), frames_leo), ("spr_mara", 32, 48, (16, 47), [frame_mara]),
               ("spr_cofre", 32, 32, (0, 0), [page_closed, page_open])]
    with w.chunk("SPRT"):
        w.ptr_list([("spr", n) for n, *_ in sprites])
        for name, sw, sh, origin, frames in sprites:
            w.mark(("spr", name))
            w.s(name)
            w.u32(sw)
            w.u32(sh)
            for v in (0, sw - 1, sh - 1, 0):  # márgenes
                w.i32(v)
            w.u32(0)
            w.u32(0)
            w.u32(1)
            w.u32(0)  # bbox
            w.u32(0)  # máscaras separadas
            w.i32(origin[0])
            w.i32(origin[1])
            w.i32(-1)
            w.u32(3)  # versión de sprite
            w.u32(0)  # normal
            w.f32(8.0)
            w.u32(0)
            w.u32(0)  # secuencia
            w.u32(0)  # nine-slice
            w.ptr_list([("tpag", f) for f in frames])
            w.u32(0)  # máscaras

    with w.chunk("BGND"):
        w.ptr_list([("bg", "ts_campo")])
        w.mark(("bg", "ts_campo"))
        w.s("ts_campo")
        w.u32(0)
        w.u32(0)
        w.u32(1)
        w.ref(("tpag", page_tiles))
        w.u32(2)
        w.u32(32)
        w.u32(32)
        w.u32(0)
        w.u32(0)
        w.u32(8)
        w.u32(1)
        w.u32(32)
        w.u32(0)
        w.u64(0)
        for t in range(32):
            w.u32(t)

    with w.chunk("SCPT"):
        w.ptr_list([("scpt", 0), ("scpt", 1)])
        for i, n in enumerate(("scr_dialogo", "gml_Script_scr_dialogo")):
            w.mark(("scpt", i))
            w.s(n)
            w.u32(i)

    with w.chunk("FONT"):
        w.ptr_list([("font", 0)])
        w.mark(("font", 0))
        w.s("fnt_pixel")
        w.s("Pixel 8")
        w.u32(8)
        w.u32(0)
        w.u32(0)
        w.u16(32)
        w.u8(1)
        w.u8(0)
        w.u32(127)
        w.ref(("tpag", page_font))
        w.f32(1.0)
        w.f32(1.0)
        w.u32(0)  # glifos

    objects = [("obj_jugador", 0), ("obj_mara", 1), ("obj_cofre", 2), ("obj_control", -1), ("obj_pared", 2)]
    with w.chunk("OBJT"):
        w.ptr_list([("obj", n) for n, _ in objects])
        for name, spr in objects:
            w.mark(("obj", name))
            w.s(name)
            w.i32(spr)
            w.u32(0 if name == "obj_pared" else 1)  # visible (las paredes no se ven al jugar)
            w.u32(1)  # managed (2022.5+)
            w.u32(1 if name == "obj_pared" else 0)  # sólido
            w.i32(0)  # profundidad
            w.u32(1 if name == "obj_control" else 0)  # persistente
            w.i32(-100)  # padre: ninguno
            w.i32(-1)  # máscara
            w.buf += bytes(20)

    with w.chunk("FEDS"):  # efectos de capa (2022.1+): sin ninguno, pero las capas llevan sus campos
        w.u32(1)
        w.u32(0)

    with w.chunk("ROOM"):
        w.ptr_list([("room", n) for n, *_ in rooms])
        for name, caption, rw, rh in rooms:
            write_room(w, name, caption, rw, rh, ROOMS[name], [n for n, _ in objects])

    with w.chunk("TPAG"):
        w.ptr_list([("tpag", p[0]) for p in pages])
        for name, atlas_i, (x, y, pw, ph), (tx, ty), (bw, bh) in pages:
            w.mark(("tpag", name))
            for v in (x, y, pw, ph, tx, ty, pw, ph, bw, bh):
                w.u16(v)
            w.i16(atlas_i)
        w.align(4)

    with w.chunk("TGIN"):
        w.u32(1)
        w.ptr_list([("tgin", 0), ("tgin", 1)])
        for i, (name, folder, pages_) in enumerate((("default", "", [0, 2]), ("mundo", "data/tex", [1]))):
            w.mark(("tgin", i))
            w.s(name)
            w.s(folder)
            w.s(".yytex")
            w.u32(2 if folder else 0)
            for k in range(5):
                w.ref(("tgl", i, k))
            for k in range(5):
                w.mark(("tgl", i, k))
                items = pages_ if k == 0 else []
                w.u32(len(items))
                for it in items:
                    w.u32(it)

    # código: el GML de gm_demo_code.py compilado a bytecode (CODE, VARI, FUNC)
    def string_index(text: str) -> int:
        w.strings.setdefault(text, None)
        return list(w.strings).index(text)

    assets = {"object": [n for n, _ in objects], "sprite": [n for n, *_ in sprites],
              "sound": [snd[0] for snd in sounds], "room": [r[0] for r in rooms], "font": ["fnt_pixel"]}
    prog = gm_compile.Program(assets, string_index)
    prog.scripts = set(gm_demo_code.SCRIPTS)
    for key, source in [*gm_demo_code.SCRIPTS.items(), *gm_demo_code.EVENTS.items()]:
        prog.add(gm_demo_code.compiled_name(key), source)
    for room, source in gm_demo_code.ROOMS.items():
        prog.add(f"gml_Room_{room}_Create", source)
    prog.write(w)

    strings = list(w.strings)
    with w.chunk("STRG"):
        w.align(4)
        w.ptr_list([("strg", i) for i in range(len(strings))])
        for i, text in enumerate(strings):
            w.align(4)
            w.mark(("strg", i))
            raw = text.encode("utf-8")
            w.u32(len(raw))
            w.mark(("str", text))
            w.buf += raw + b"\0"
        w.align(4)

    tex_blobs = [encode_2zoq(tex0.img.w, tex0.img.h, bytes(tex0.img.px)), None, tex2.img.png()]
    external = encode_2zoq(tex1.img.w, tex1.img.h, bytes(tex1.img.px))
    with w.chunk("TXTR"):
        atlases = [tex0, tex1, tex2]
        w.ptr_list([("txtr", i) for i in range(3)])
        for i, blob in enumerate(tex_blobs):
            w.mark(("txtr", i))
            w.u32(0)
            w.u32(0)
            w.u32(len(blob) if blob else len(external))
            w.u32(atlases[i].img.w)
            w.u32(atlases[i].img.h)
            w.u32(0)  # índice dentro de su grupo
            if blob:
                w.ref(("blob", i))
            else:
                w.u32(0)  # externa
        for i, blob in enumerate(tex_blobs):
            if blob:
                w.align(128)
                w.mark(("blob", i))
                w.buf += blob
        w.align(4)

    wav_a = WAV_A.read_bytes()
    with w.chunk("AUDO"):
        w.ptr_list([("audo", 0)])
        w.mark(("audo", 0))
        w.u32(len(wav_a))
        w.buf += wav_a
        w.align(4)

    data_win = w.finish()

    g = Writer()
    g.buf += b"FORM"
    g.u32(0)
    wav_b = WAV_B.read_bytes()
    with g.chunk("AUDO"):
        g.ptr_list([("audo", 0)])
        g.mark(("audo", 0))
        g.u32(len(wav_b))
        g.buf += wav_b
        g.align(4)

    return {
        "data.win": data_win,
        "audiogroup1.dat": g.finish(),
        "data/tex/mundo_0.yytex": external,
        "mus/bosque.wav": wav_b,
        "options.ini": b"[Windows]\r\nSteam=0\r\n",
    }


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    for rel, data in build().items():
        p = OUT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    print(f"Listo: {OUT}")


if __name__ == "__main__":
    main()
