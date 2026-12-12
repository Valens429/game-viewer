"""Clickteam Fusion: lector de un juego publicado (el .exe, o el .ccn / .dat que lo acompaña).

El ejecutable de Fusion 2.5 es el runtime de siempre con los datos del juego pegados al final: después de las
secciones del PE viene un bloque de extensiones (`77 77 77 77`) y, a continuación, la firma `PAME` (ANSI) o `PAMU`
(Unicode) con la versión y una lista de chunks: `id u16 | flags u16 | tamaño u32 | datos`.

Flags de un chunk: 0 = en claro, 1 = comprimido (zlib: `u32 tamaño original | u32 tamaño comprimido | zlib`),
2 = cifrado, 3 = cifrado y comprimido (`u32 tamaño original | RC4(u32 tamaño comprimido | zlib)`). La clave es el
nombre de la aplicación seguido del nombre del archivo del editor (`.mfa`), y el cifrado es RC4 estándar. La clave
no se asume: se prueban unas pocas combinaciones y se queda la que descomprime bien el primer chunk cifrado.

Escrito a partir de la estructura del formato (y verificado contra juegos reales), sin código de otros proyectos.
Nada del juego se ejecuta: solo se leen datos.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from itertools import permutations

from .gmwin import encode_png

SIGNATURES = (b"PAMU", b"PAME")
EXTENSIONS = (".exe", ".ccn", ".dat")
FIRST_CHUNK = 0x2223  # AppHeader: es siempre el primero

# chunks de la aplicación
C_HEADER, C_NAME, C_AUTHOR, C_MENU = 0x2223, 0x2224, 0x2225, 0x2226
C_EDITOR, C_TARGET, C_ABOUT, C_COPYRIGHT = 0x222E, 0x222F, 0x223A, 0x223B
C_GLOBAL_VALUES, C_GLOBAL_STRINGS, C_FRAME_HANDLES = 0x2232, 0x2233, 0x222B
C_EXTENSIONS = 0x2234
# chunks de un frame
C_FRAME, C_FRAME_HEADER, C_FRAME_NAME, C_FRAME_INSTANCES, C_FRAME_EVENTS = 0x3333, 0x3334, 0x3335, 0x3338, 0x333D
C_LAYERS = 0x3341
# objetos: cabeceras (16 bytes cada una), nombres, y un registro comprimido por objeto
C_OBJ_HEADERS, C_OBJ_NAMES, C_OBJ_DATA = 0x2253, 0x2254, 0x2256
TYPE_NAMES = {0: "backdrop rápido", 1: "fondo", 2: "activo", 3: "texto", 4: "pregunta", 5: "puntaje", 6: "vidas",
              7: "contador", 8: "texto enriquecido", 9: "subaplicación"}
# bancos
C_IMAGES, C_FONTS, C_SOUNDS, C_MUSICS = 0x6666, 0x6667, 0x6668, 0x6669
C_LAST = 0x7F7F


class CfError(Exception):
    pass


# ------------------------------------------------------------------ detección
def pe_end(head: bytes) -> int | None:
    """Dónde termina la última sección de un .exe (de ahí en adelante están los datos del juego)."""
    if len(head) < 0x40 or head[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", head, 0x3C)[0]
    if pe + 24 > len(head) or head[pe:pe + 4] != b"PE\0\0":
        return None
    nsec = struct.unpack_from("<H", head, pe + 6)[0]
    opt = struct.unpack_from("<H", head, pe + 20)[0]
    end = 0
    for i in range(nsec):
        o = pe + 24 + opt + 40 * i
        if o + 24 > len(head):
            return None
        size, ptr = struct.unpack_from("<II", head, o + 16)
        end = max(end, size + ptr)
    return end


def find_pack(buf, start: int = 0) -> int | None:
    """Posición de la firma `PAME`/`PAMU` cuyo primer chunk es el AppHeader, o None."""
    for sig in SIGNATURES:
        pos = start
        while True:
            pos = buf.find(sig, pos)
            if pos < 0:
                break
            if pos + 18 <= len(buf) and struct.unpack_from("<H", buf, pos + 16)[0] == FIRST_CHUNK:
                return pos
            pos += 1
    return None


def pack_offset(head: bytes) -> int | None:
    """Con el bloque de extensiones (`77 77 77 77`, cabecera y tamaño) se sabe dónde empieza `PAME`/`PAMU`: a
    `tamaño - 32` bytes de donde termina el PE. `head` son los 16 primeros bytes que siguen al PE."""
    if len(head) < 16:
        return None
    magic, tag, _, size = struct.unpack_from("<IIII", head)
    return size - 32 if magic == 0x77777777 and tag == 0x12478749 and size >= 32 else None


def probe(fh) -> bool:
    """¿Este archivo (abierto en binario) es un juego de Fusion? Solo mira la cabecera, sin leerlo entero."""
    try:
        head = fh.read(4096)
        end = pe_end(head)
        if end is None:  # .ccn / .dat: la firma está al principio
            i = min((j for j in (head.find(s) for s in SIGNATURES) if j >= 0), default=-1)
            return 0 <= i <= 64 and len(head) >= i + 18 and struct.unpack_from("<H", head, i + 16)[0] == FIRST_CHUNK
        fh.seek(end)
        rel = pack_offset(fh.read(16))
        if rel is None:
            return False
        fh.seek(end + rel)
        tail = fh.read(18)
        return tail[:4] in SIGNATURES and struct.unpack_from("<H", tail, 16)[0] == FIRST_CHUNK
    except (OSError, ValueError, struct.error):
        return False


# --------------------------------------------------------------- criptografía
def rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray(len(data))
    for n, c in enumerate(data):
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out[n] = c ^ s[(s[i] + s[j]) & 255]
    return bytes(out)


def lz4_block(src: bytes, size: int) -> bytes:
    """Bloque LZ4 sin cabecera (así vienen las imágenes comprimidas de las compilaciones recientes)."""
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        ln = token & 15
        if ln == 15:
            while True:
                b = src[i]
                i += 1
                ln += b
                if b != 255:
                    break
        ln += 4
        if off == 0 or off > len(out):
            raise CfError("LZ4 inválido")
        for _ in range(ln):
            out.append(out[-off])
    return bytes(out[:size]) if size else bytes(out)


def _inflate(data: bytes) -> bytes:
    """zlib que tolera bytes de sobra al final (los chunks cifrados se rellenan)."""
    if data[:1] != b"\x78":
        raise zlib.error("no es zlib")
    return zlib.decompressobj().decompress(data)


# ----------------------------------------------------------------- estructuras
@dataclass
class Frame:
    index: int
    name: str
    width: int
    height: int
    background: tuple[int, int, int]
    instances: int
    placed: list[Instance] = field(default_factory=list)
    layers: list[dict] = field(default_factory=list)
    span: tuple[int, int] = (0, 0)  # dónde están sus datos dentro del archivo


@dataclass
class ObjectInfo:
    """Un objeto del juego (lo que se arrastra al frame): su tipo, su nombre y, si se pudo leer, su aspecto."""
    handle: int
    type: int
    name: str
    image: int | None = None  # imagen del primer cuadro (activos) o del fondo
    size: tuple[int, int] | None = None  # ancho y alto, si no los da la imagen
    text: str | None = None
    color: tuple[int, int, int] | None = None
    font: int | None = None  # fuente del primer párrafo (referencia al banco de fuentes)
    align: int = 0  # 0 izquierda, 1 centro, 2 derecha
    counter: tuple[int, list[int]] | None = None  # (valor inicial, imágenes de 0-9, -, +, . y e)
    ext: str | None = None  # extensiones comunes que se pueden dibujar: "button" o "edit"
    caption: str | None = None  # el texto de un botón
    ext_font: tuple[int, str] | None = None  # (alto, tipografía) de un botón o caja de texto
    data: bytes = field(default=b"", repr=False)

    @property
    def type_name(self) -> str:
        return TYPE_NAMES.get(self.type, "extensión" if self.type >= 32 else f"tipo {self.type}")


@dataclass
class Instance:
    object: int  # handle del objeto
    id: int
    x: int
    y: int
    layer: int


@dataclass
class ImageInfo:
    handle: int
    width: int
    height: int
    mode: int
    flags: int
    hotspot: tuple[int, int]
    pos: int  # dónde empieza la entrada dentro del banco
    packed: bytes = field(default=b"", repr=False)  # cabecera + datos sin descomprimir


class CfGame:
    """Un juego de Clickteam Fusion leído de su .exe / .ccn."""

    kind = "clickteam"

    def __init__(self, buf, path: str = "") -> None:
        self.path = path
        self.buf = buf
        self.warnings: list[str] = []
        self.virtual: dict[str, str] = {}
        self._images: dict[int, ImageInfo] = {}
        self._key: bytes | None = None
        self._key_tried = False
        start = 0
        off = None
        end = pe_end(bytes(buf[:4096]))
        if end:
            start = end
            rel = pack_offset(bytes(buf[end:end + 16]))
            if rel is not None and bytes(buf[end + rel:end + rel + 4]) in SIGNATURES:
                off = end + rel
        if off is None:
            off = find_pack(buf, start)
        if off is None:
            raise CfError("No es un juego de Clickteam Fusion (no se encontró la firma PAME/PAMU)")
        self.unicode = bytes(buf[off:off + 4]) == b"PAMU"
        self.runtime, self.subversion, self.product, self.build = struct.unpack_from("<HHII", buf, off + 4)
        self.pack_offset = off
        self.chunks = self._scan(off + 16, len(buf))
        self._strings: dict[int, str] = {}
        self._read_info()
        self.frames = self._read_frames()
        self._read_images()
        self._read_fonts()
        self._read_objects()

    # ---- chunks
    def _scan(self, pos: int, end: int, nested: bool = False) -> list[tuple[int, int, int, int]]:
        out = []
        while pos + 8 <= end:
            cid, flags, size = struct.unpack_from("<HHI", self.buf, pos)
            if pos + 8 + size > end:
                self.warnings.append(f"Chunk 0x{cid:04X} cortado en la posición {pos}")
                break
            out.append((cid, flags, pos + 8, size))
            pos += 8 + size
            if cid == C_LAST and not nested:
                break
            if cid == C_LAST:
                break
        return out

    def _raw(self, flags: int, start: int, size: int, cid: int) -> bytes:
        return self.decode(flags, bytes(self.buf[start:start + size]))

    def decode(self, flags: int, body: bytes) -> bytes:
        """Lo que hay dentro de un chunk según sus flags (comprimido, cifrado)."""
        if flags == 0:
            return body
        if flags == 1:
            _, comp = struct.unpack_from("<II", body)
            return zlib.decompress(body[8:8 + comp])
        key = self._get_key()
        if flags == 2:
            return rc4(key, body) if key else body
        if flags == 3:
            if not key:
                raise CfError("chunk cifrado y no se pudo deducir la clave")
            return _inflate(rc4(key, body[4:])[4:])
        raise CfError(f"flags desconocidos: {flags}")

    def sub_chunks(self, data: bytes) -> list[tuple[int, int, bytes]]:
        """Los chunks que van uno detrás de otro dentro de `data` (un objeto, un frame…): (id, flags, cuerpo)."""
        out, pos = [], 0
        while pos + 8 <= len(data):
            cid, flags, size = struct.unpack_from("<HHI", data, pos)
            out.append((cid, flags, data[pos + 8:pos + 8 + size]))
            pos += 8 + size
            if cid == C_LAST:
                break
        return out

    def chunk(self, cid: int, chunks: list | None = None) -> bytes | None:
        for c, flags, start, size in chunks if chunks is not None else self.chunks:
            if c == cid:
                try:
                    return self._raw(flags, start, size, cid)
                except (zlib.error, struct.error, CfError, IndexError) as exc:
                    self.warnings.append(f"No se pudo leer el chunk 0x{cid:04X}: {exc}")
                    return None
        return None

    def _text(self, cid: int, chunks: list | None = None) -> str:
        data = self.chunk(cid, chunks)
        if not data:
            return ""
        if self.unicode:
            return data.decode("utf-16le", "replace").split("\0", 1)[0]
        return data.split(b"\0", 1)[0].decode("cp1252", "replace")

    def _get_key(self) -> bytes | None:
        if self._key_tried:
            return self._key
        self._key_tried = True
        name, editor, copy = self._text(C_NAME), self._text(C_EDITOR), self._text(C_COPYRIGHT)
        parts = {"n": name, "e": editor, "c": copy, "t": self._text(C_TARGET)}
        test = next(((f, s, z) for c, f, s, z in self.chunks if f == 3 and z > 8), None)
        if test is None:  # nada cifrado que probar: la clave habitual
            self._key = (name + editor).encode("utf-8")
            return self._key
        body = bytes(self.buf[test[1]:test[1] + test[2]])
        for combo in ("ne", "nce", "cne", "en", "nec", "n", "e", "net", "ten"):
            for enc in ("utf-8", "cp1252", "utf-16le", "lowbyte"):
                text = "".join(parts[k] for k in combo)
                key = bytes(ord(ch) & 255 for ch in text) if enc == "lowbyte" else text.encode(enc, "replace")
                for cap in (len(key), 128):
                    k = key[:cap]
                    if not k:
                        continue
                    try:
                        _inflate(rc4(k, body[4:])[4:])
                    except (zlib.error, ValueError):
                        continue
                    self._key = k
                    return k
        self.warnings.append("No se pudo deducir la clave de cifrado: los frames y sus datos no se pueden leer.")
        return None

    # ---- información de la aplicación
    def _read_info(self) -> None:
        self.name = self._text(C_NAME)
        self.author = self._text(C_AUTHOR)
        self.copyright = self._text(C_COPYRIGHT)
        self.about = self._text(C_ABOUT)
        self.editor_file = self._text(C_EDITOR)
        self.target_file = self._text(C_TARGET)
        self.window = (0, 0)
        head = self.chunk(C_HEADER)
        if head and len(head) >= 16:
            self.window = struct.unpack_from("<HH", head, 12)
        self.bank_counts: dict[str, int] = {}
        for label, cid in (("images", C_IMAGES), ("fonts", C_FONTS), ("sounds", C_SOUNDS), ("musics", C_MUSICS)):
            for c, flags, start, size in self.chunks:
                if c == cid and flags == 0 and size >= 4:
                    self.bank_counts[label] = struct.unpack_from("<I", self.buf, start)[0]
        if not self.name:
            self.name = self.target_file.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]

    # ---- fuentes
    def _read_fonts(self) -> None:
        """El banco de fuentes (0x6667): por cada una, su altura en píxeles, el peso, cursiva y el nombre."""
        self.fonts: dict[int, dict] = {}
        d = self.chunk(C_FONTS)
        if not d or len(d) < 4:
            return
        n, pos = struct.unpack_from("<I", d)[0], 4
        for _ in range(n):
            if pos + 12 > len(d):
                break
            handle, _dec, comp = struct.unpack_from("<III", d, pos)
            try:
                raw = _inflate(d[pos + 12:pos + 12 + comp])
                height, _w, _e, _o, weight = struct.unpack_from("<iiiii", raw, 12)
                face = raw[40:40 + 64].decode("utf-16le", "replace").split("\0")[0] if self.unicode \
                    else raw[40:72].split(b"\0")[0].decode("cp1252", "replace")
                self.fonts[handle] = {"size": abs(height) or 16, "bold": weight >= 600, "italic": bool(raw[32]),
                                      "face": face}
            except (struct.error, zlib.error, ValueError):
                pass
            pos += 12 + comp

    def path_of(self, handle: int) -> dict | None:
        """El movimiento por camino ("Path Movement") de un objeto activo, si lo tiene.

        En los datos del objeto hay una lista de movimientos (cada uno con su tipo; el 5 es el camino). El camino
        guarda cuántos pasos tiene, la velocidad máxima y si se repite; cada paso (20 bytes) trae la velocidad, la
        dirección (0-31), el desplazamiento (dx, dy) respecto al punto anterior, el coseno y el seno de la
        dirección, la longitud y la pausa en centésimas de segundo. Se comprobó con tres juegos: la longitud
        coincide con la hipotenusa de (dx, dy) y el seno y el coseno con su ángulo."""
        o = self.objects.get(handle)
        if o is None or o.type != 2 or len(o.data) < 12:
            return None
        d = o.data
        try:
            mo = struct.unpack_from("<H", d, 6)[0]
            if not mo:
                return None
            for k in range(struct.unpack_from("<I", d, mo)[0]):
                _n, _i, off, size = struct.unpack_from("<IIII", d, mo + 4 + 16 * k)
                b = d[mo + off:mo + off + size]
                if len(b) < 24 or struct.unpack_from("<H", b, 2)[0] != 5:
                    continue
                count = struct.unpack_from("<H", b, 12)[0]
                steps = []
                for s in range(min(count, 64)):
                    p = 24 + 20 * s
                    if p + 14 > len(b):
                        break
                    speed, direction, dx, dy, _cos, _sin, length, pause = struct.unpack_from("<BBhhhhHH", b, p)
                    steps.append({"speed": speed, "dx": dx, "dy": dy, "length": length, "pause": pause})
                if not steps:
                    return None
                return {"steps": steps, "start": bool(b[4]), "loop": bool(b[18]), "reverse": bool(b[20]),
                        "speed": struct.unpack_from("<H", b, 16)[0]}
        except (struct.error, IndexError):
            return None
        return None

    def font_for(self, ref: int | None) -> dict | None:
        """La fuente que usa un texto (en builds desde la 284 las referencias son de base 0, como las imágenes)."""
        if ref is None:
            return None
        return self.fonts.get(ref + 1 if self.build >= 284 else ref) or self.fonts.get(ref)

    # ---- frames
    def _read_frames(self) -> list[Frame]:
        frames = []
        for c, flags, start, size in self.chunks:
            if c != C_FRAME:
                continue
            subs = self._scan(start, start + size, nested=True)
            head = self.chunk(C_FRAME_HEADER, subs) or b""
            width, height = struct.unpack_from("<II", head) if len(head) >= 8 else (0, 0)
            bg = tuple(head[8:11]) if len(head) >= 12 else (0, 0, 0)
            inst = self.chunk(C_FRAME_INSTANCES, subs)
            count = struct.unpack_from("<I", inst)[0] if inst and len(inst) >= 4 else 0
            placed = []
            for i in range(count):  # 20 bytes: instancia u16, objeto u16, x i32, y i32, padre u16 u16, capa u16, ?
                if 4 + 20 * (i + 1) > len(inst):
                    break
                iid, obj, x, y, _pt, _ph, layer, _ = struct.unpack_from("<HHiiHHHH", inst, 4 + 20 * i)
                placed.append(Instance(obj, iid, x, y, layer))
            idx = len(frames)
            frames.append(Frame(idx, self._text(C_FRAME_NAME, subs) or f"Frame {idx + 1}", width, height,
                                (bg[0], bg[1], bg[2]), count, placed, self._read_layers(self.chunk(C_LAYERS, subs)),
                                (start, size)))
        return frames

    def frame_handles(self) -> list[int]:
        """Qué frame es cada identificador ("handle"): los saltos a un frame guardan el identificador, no la posición,
        y esta tabla lo traduce. La posición en el archivo ya es el orden del storyboard."""
        data = self.chunk(C_FRAME_HANDLES)
        if not data:
            return list(range(len(self.frames)))
        return list(struct.unpack_from(f"<{len(data) // 2}H", data))

    def extension_names(self) -> dict[int, str]:
        """Las extensiones del juego: tipo de objeto → nombre del .mfx (sin la extensión), en minúsculas."""
        d = self.chunk(C_EXTENSIONS)
        out: dict[int, str] = {}
        if not d or len(d) < 4:
            return out
        pos = 4  # cantidad y precarga
        while pos + 16 <= len(d):
            size, handle = struct.unpack_from("<hH", d, pos)
            size = abs(size)
            if size < 16:
                break
            raw = d[pos + 16:pos + size]
            name = raw.decode("utf-16le" if self.unicode else "cp1252", "replace").split("\0", 1)[0]
            out[32 + handle] = name.lower().removesuffix(".mfx")
            pos += size
        return out

    def frame_groups(self, index: int) -> list:
        """Los grupos de eventos de un frame (condiciones y acciones, ver `cfevents`)."""
        from . import cfevents
        start, size = self.frames[index].span
        data = self.chunk(C_FRAME_EVENTS, self._scan(start, start + size, nested=True))
        return cfevents.parse_events(data) if data else []

    def _read_layers(self, data: bytes | None) -> list[dict]:
        out: list[dict] = []
        if not data or len(data) < 4:
            return out
        n, pos = struct.unpack_from("<I", data)[0], 4
        for i in range(n):
            if pos + 20 > len(data):
                break
            flags, xc, yc = struct.unpack_from("<Iff", data, pos)
            pos += 20  # flags, coeficientes x e y, fondos (cantidad e índice)
            end = pos
            while end + 1 < len(data) and data[end:end + 2] != b"\0\0":
                end += 2
            name = data[pos:end].decode("utf-16le", "replace") if self.unicode else ""
            if not self.unicode:
                end = data.find(b"\0", pos)
                end = len(data) if end < 0 else end
                name = data[pos:end].decode("cp1252", "replace")
                pos = end + 1
            else:
                pos = end + 2
            out.append({"name": name or f"Layer {i + 1}", "flags": flags, "x": round(xc, 3), "y": round(yc, 3)})
        return out

    # ---- objetos
    def _read_objects(self) -> None:
        self.objects: dict[int, ObjectInfo] = {}
        heads, names = self.chunk(C_OBJ_HEADERS), self.chunk(C_OBJ_NAMES)
        raw = next(((s, z) for c, f, s, z in self.chunks if c == C_OBJ_DATA), None)
        if not heads or raw is None:
            return
        recs, pos, end = [], raw[0], raw[0] + raw[1]
        while pos + 8 <= end:
            comp = struct.unpack_from("<I", self.buf, pos + 4)[0]
            try:
                recs.append(zlib.decompress(bytes(self.buf[pos + 8:pos + 8 + comp])))
            except zlib.error:
                recs.append(b"")
            pos += 8 + comp
        nm, i = [], 0
        for _ in range(len(heads) // 16):
            if self.unicode:
                j = i
                while j + 1 < len(names or b"") and names[j:j + 2] != b"\0\0":
                    j += 2
                nm.append((names or b"")[i:j].decode("utf-16le", "replace"))
                i = j + 2
            else:
                j = (names or b"").find(b"\0", i)
                j = len(names or b"") if j < 0 else j
                nm.append((names or b"")[i:j].decode("cp1252", "replace"))
                i = j + 1
        for k in range(min(len(heads) // 16, len(recs))):
            handle, typ = struct.unpack_from("<Hh", heads, k * 16)
            obj = ObjectInfo(handle, typ, nm[k] if k < len(nm) else "", data=recs[k])
            try:
                self._look(obj)
            except (struct.error, IndexError):
                pass
            self.objects[handle] = obj

    def _look(self, o: ObjectInfo) -> None:
        """Saca el aspecto de un objeto: la imagen del primer cuadro (activos y fondos) o el texto."""
        d = o.data
        if o.type == 1 and len(d) >= 18:  # fondo: tamaño e imagen
            o.size = struct.unpack_from("<II", d, 8)
            o.image = struct.unpack_from("<H", d, 16)[0]
        elif o.type == 2 and len(d) > 8:  # activo: animación → dirección → primer cuadro
            a = struct.unpack_from("<H", d, 4)[0]
            if not a:
                return
            count = struct.unpack_from("<H", d, a + 2)[0]
            offs = [struct.unpack_from("<H", d, a + 4 + 2 * i)[0] for i in range(count)]
            for ao in offs:
                if not ao:
                    continue
                anim = a + ao
                dirs = [struct.unpack_from("<H", d, anim + 2 * i)[0] for i in range(32)]
                for do in dirs:
                    if not do:
                        continue
                    frames = struct.unpack_from("<H", d, anim + do + 6)[0]
                    if frames:
                        o.image = struct.unpack_from("<H", d, anim + do + 8)[0]
                        return
        elif o.type == 7 and len(d) >= 154:  # contador que se muestra con imágenes de dígitos
            try:
                kind, count = struct.unpack_from("<H", d, 144)[0], struct.unpack_from("<H", d, 150)[0]
                if kind == 1 and 10 <= count <= 16 and 152 + 2 * count <= len(d):
                    o.counter = (struct.unpack_from("<i", d, 118)[0],
                                 [struct.unpack_from("<H", d, 152 + 2 * i)[0] for i in range(count)])
            except struct.error:
                o.counter = None
        elif o.type >= 32 and len(d) >= 140:
            self._look_extension(o)
        elif o.type == 3 and len(d) > 40:  # texto: ventana de texto con párrafos
            t = struct.unpack_from("<I", d, 36)[0]
            if not t:
                return
            _, w, h, n = struct.unpack_from("<IIII", d, t)
            o.size = (w, h)
            paras = []
            for i in range(min(n, 200)):
                p = t + struct.unpack_from("<I", d, t + 16 + 4 * i)[0]
                if i == 0:
                    o.color = (d[p + 4], d[p + 5], d[p + 6])
                    o.font = struct.unpack_from("<H", d, p)[0]
                    o.align = struct.unpack_from("<H", d, p + 2)[0] & 3
                if self.unicode:
                    e = p + 8
                    while e + 1 < len(d) and d[e:e + 2] != b"\0\0":
                        e += 2
                    paras.append(d[p + 8:e].decode("utf-16le", "replace"))
                else:
                    e = d.find(b"\0", p + 8)
                    paras.append(d[p + 8:e if e >= 0 else len(d)].decode("cp1252", "replace"))
            o.text = "\n".join(paras)

    def _look_extension(self, o: ObjectInfo) -> None:
        """Los botones y las cajas de texto de Fusion son extensiones, pero todas comparten la misma cabecera: el
        identificador de 4 letras (al revés) está en el byte 46, los datos propios empiezan en el 116 y, 20 bytes
        después, vienen el ancho y el alto (u16). En los botones el título está más adelante, y la tipografía
        (alto negativo, tipo y nombre) en el 148 y el 172. El resto de extensiones tienen formatos propios y se
        dejan como recuadro."""
        d = o.data
        sig = d[46:50][::-1]
        kind = {b"Btn0": "button", b"Ez00": "edit"}.get(sig)
        if not kind:
            return
        try:
            w, h = struct.unpack_from("<HH", d, 136)
            if not (0 < w < 4000 and 0 < h < 4000):
                return
            o.size = (w, h)
            o.ext = kind
            height = abs(struct.unpack_from("<i", d, 148)[0]) or 13
            fo = 172 if kind == "button" else 168
            face = d[fo:fo + 64].decode("utf-16le", "replace").split("\0", 1)[0] if self.unicode else ""
            o.ext_font = (height, face or "Tahoma")
            if kind == "button" and self.unicode and len(d) > 264:
                e = 262
                while e + 1 < len(d) and d[e:e + 2] != b"\0\0":
                    e += 2
                o.caption = d[262:e].decode("utf-16le", "replace")
        except (struct.error, IndexError):
            o.ext = None

    def hidden_at_start(self, index: int) -> set[int]:
        """Los objetos que el propio frame esconde al empezar: en un grupo cuya única condición es "inicio del frame",
        la acción "hacerse invisible" (número 26 en activos, textos, contadores y extensiones). Los eventos son la
        única fuente: el editor los muestra a todos en su posición, y son los que luego se mueven o se muestran."""
        from . import cfevents  # noqa: F401 - el tipo de los grupos
        hidden: set[int] = set()
        try:
            groups = self.frame_groups(index)
        except (struct.error, IndexError, ValueError, zlib.error):
            return hidden
        for g in groups:
            if len(g.conditions) == 1 and (g.conditions[0].type, g.conditions[0].num) == (-3, -1):
                for a in g.actions:
                    if a.type >= 2 and a.num == 26 and not a.params:
                        hidden.add(a.obj)
                    elif a.type >= 2 and a.num == 27 and not a.params:
                        hidden.discard(a.obj)
        return hidden

    def frame_view(self, index: int) -> dict | None:
        """Lo necesario para dibujar un frame: sus objetos colocados, con posición, tamaño e imagen."""
        if not 0 <= index < len(self.frames):
            return None
        f = self.frames[index]
        items = []
        hidden = self.hidden_at_start(index)
        for n, ins in enumerate(f.placed):
            o = self.objects.get(ins.object)
            im = self._images.get(o.image) if o and o.image is not None else None
            w, h = (im.width, im.height) if im else (o.size if o and o.size else (None, None))
            x, y = ins.x, ins.y
            digits = None
            if o and o.counter:  # el valor inicial, dígito a dígito, con las imágenes del propio contador
                value, imgs = o.counter
                glyphs = [self._images.get(imgs[("0123456789-+.e".index(ch))]) if "0123456789-+.e".index(ch) < len(imgs) else None
                          for ch in str(value)]
                if glyphs and all(glyphs):
                    digits = [f"images/{g.handle}.png" for g in glyphs]
                    w, h = sum(g.width for g in glyphs), max(g.height for g in glyphs)
            if im:  # los activos se colocan por su punto de enganche
                x, y = x - im.hotspot[0], y - im.hotspot[1]
            items.append({
                "id": n, "object": ins.object, "name": o.name if o else None, "type": o.type_name if o else None,
                "x": x, "y": y, "w": w, "h": h, "layer": ins.layer,
                "image": f"images/{im.handle}.png" if im else None,
                "text": o.text if o else None, "color": list(o.color) if o and o.color else None,
                "hidden": ins.object in hidden,
                "font": self.font_for(o.font) if o and o.text is not None else None,
                "align": o.align if o else 0,
                "digits": digits,
                "ext": o.ext if o else None, "caption": o.caption if o else None,
                "ext_font": list(o.ext_font) if o and o.ext_font else None,
                "path": self.path_of(ins.object),
            })
        return {"index": f.index, "name": f.name, "width": f.width, "height": f.height,
                "background": list(f.background), "layers": f.layers, "instances": items}

    # ---- imágenes
    def _read_images(self) -> None:
        bank = next(((s, z) for c, f, s, z in self.chunks if c == C_IMAGES and f == 0), None)
        if bank is None:
            return
        start, size = bank
        data = bytes(self.buf[start:start + size])
        count = struct.unpack_from("<I", data)[0]
        pos = 4
        for _ in range(count):
            try:
                handle, second = struct.unpack_from("<II", data, pos)
                if second == 0xFFFFFFFF:  # sin comprimir: handle, -1, checksum, referencias, tamaño, datos
                    n = struct.unpack_from("<I", data, pos + 16)[0]  # tamaño de los datos, sin los 20 bytes de cabecera
                    packed = data[pos + 8:pos + 40 + n]
                    nxt = pos + 40 + n
                else:  # handle, tamaño original, tamaño comprimido, zlib(checksum, referencias, tamaño, datos)
                    comp = struct.unpack_from("<I", data, pos + 8)[0]
                    packed = zlib.decompress(data[pos + 12:pos + 12 + comp])
                    nxt = pos + 12 + comp
                body = packed  # los dos casos empiezan en `checksum`
                w, h, mode, flags = struct.unpack_from("<HHBB", body, 12)
                hx, hy = struct.unpack_from("<HH", body, 20)
            except (struct.error, zlib.error, IndexError):
                self.warnings.append("El banco de imágenes está dañado a partir de la imagen "
                                     f"{len(self._images) + 1}; se muestran las anteriores.")
                break
            if self.build >= 284:  # desde esa compilación los números de imagen empiezan en 0
                handle -= 1
            self._images[handle] = ImageInfo(handle, w, h, mode, flags, (hx, hy), pos, body)
            self.virtual[f"images/{handle}.png"] = str(handle)
            pos = nxt

    def image_png(self, handle: int) -> bytes | None:
        im = self._images.get(handle)
        if im is None:
            return None
        body = im.packed
        w, h, mode, flags = im.width, im.height, im.mode, im.flags
        trans = body[28:31]  # r, g, b del color transparente
        data = body[32:]
        if flags & 0x08:  # comprimido
            size = struct.unpack_from("<I", data)[0]
            blob = data[4:]
            data = zlib.decompress(blob) if blob[:1] == b"\x78" else lz4_block(blob, size)
        if flags & 0x07:
            return None  # RLE: sin soporte todavía
        rgba = bytearray(w * h * 4)
        if mode == 4:  # BGR 24 bits, filas alineadas a 2 bytes
            stride = ((w * 3 + 1) // 2) * 2
            if len(data) < stride * h:
                stride = w * 3
            if len(data) < stride * h:
                return None
            rows = b"".join(data[y * stride:y * stride + w * 3] for y in range(h))
            rgba[0::4], rgba[1::4], rgba[2::4] = rows[2::3], rows[1::3], rows[0::3]
            key = bytes((trans[2], trans[1], trans[0]))  # el transparente, en el orden del archivo (BGR)
            alpha = bytearray(b"\xff" * (w * h))
            i = rows.find(key)
            while i >= 0:  # solo vale si cae en un límite de píxel
                if i % 3 == 0:
                    alpha[i // 3] = 0
                    i = rows.find(key, i + 3)
                else:
                    i = rows.find(key, i + 1)
            rgba[3::4] = alpha
        elif mode == 8:  # BGRA 32 bits
            if len(data) < w * h * 4:
                return None
            rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = data[2:w * h * 4:4], data[1:w * h * 4:4], data[0:w * h * 4:4], data[3:w * h * 4:4]
        else:
            return None
        return encode_png(w, h, bytes(rgba))

    # ---- interfaz común con GameMaker (loader)
    def allows(self, rel: str) -> bool:
        return rel in self.virtual

    def read(self, rel: str) -> bytes:
        handle = self.virtual.get(rel)
        if handle is None:
            raise KeyError(rel)
        png = self.image_png(int(handle))
        if png is None:
            raise CfError(f"La imagen {handle} usa un formato que todavía no se puede mostrar")
        return png

    def summary(self) -> dict:
        return {
            "kind": "clickteam",
            "name": self.name,
            "author": self.author,
            "copyright": self.copyright,
            "editor_file": self.editor_file,
            "target_file": self.target_file,
            "unicode": self.unicode,
            "build": self.build,
            "runtime": "2.5" if self.runtime == 0x0302 else f"{self.runtime >> 8}.{self.runtime & 255}",
            "window": {"width": self.window[0], "height": self.window[1]},
            "counts": {"frames": len(self.frames), "images": len(self._images),
                       **{k: v for k, v in self.bank_counts.items() if k != "images"}},
            "frames": [{"index": f.index, "name": f.name, "width": f.width, "height": f.height,
                        "background": list(f.background), "instances": f.instances} for f in self.frames],
            "objects": [{"handle": o.handle, "name": o.name, "type": o.type_name} for o in self.objects.values()],
            "images": [{"handle": i.handle, "width": i.width, "height": i.height, "mode": i.mode,
                        "file": f"images/{i.handle}.png"} for i in self._images.values()],
        }
