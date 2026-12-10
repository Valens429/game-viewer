"""RPG Maker XP / VX / VX Ace (RGSS): datos en Marshal de Ruby y archivos empaquetados.

- `loads()`: lee el formato Marshal 4.8 de Ruby (`.rxdata`, `.rvdata`, `.rvdata2`) y devuelve
  estructuras de Python. Es un lector de datos: nunca crea objetos de Ruby ni ejecuta nada;
  cada objeto pasa a ser un `dict` con su clase en `"__class__"` y sus variables sin la `@`.
- `read_archive_index()` / `read_archive_member()`: archivos `Game.rgssad` (XP), `.rgss2a` (VX)
  y `.rgss3a` (VX Ace), que vienen cifrados con un XOR que avanza con cada palabra.
- `to_mv()`: pasa los objetos de RPG Maker XP a la misma forma que usan los `.json` de MV/MZ
  (nombres en camelCase y parámetros de comandos con el orden de MV), así el conversor de
  eventos es uno solo.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from typing import Any, BinaryIO

ARCHIVE_EXT = (".rgssad", ".rgss2a", ".rgss3a")
DATA_EXT = {".rxdata": "XP", ".rvdata": "VX", ".rvdata2": "VX Ace"}
MAX_DEPTH = 400


class MarshalError(Exception):
    pass


class ArchiveError(Exception):
    pass


# ------------------------------------------------------------------ Marshal
class _Reader:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.i = 0
        self.symbols: list[str] = []
        self.objects: list[Any] = []
        self.depth = 0

    def byte(self) -> int:
        if self.i >= len(self.d):
            raise MarshalError("datos incompletos")
        b = self.d[self.i]
        self.i += 1
        return b

    def bytes_(self, n: int) -> bytes:
        if n < 0 or self.i + n > len(self.d):
            raise MarshalError("datos incompletos")
        b = self.d[self.i:self.i + n]
        self.i += n
        return b

    def long(self) -> int:
        c = self.byte()
        if c > 127:
            c -= 256
        if c == 0:
            return 0
        if 5 < c < 128:
            return c - 5
        if -129 < c < -5:
            return c + 5
        n = abs(c)
        raw = int.from_bytes(self.bytes_(n), "little")
        return raw if c > 0 else raw - (1 << (8 * n))

    def raw_string(self) -> bytes:
        return self.bytes_(self.long())

    def symbol(self) -> str:
        t = chr(self.byte())
        if t == ";":
            idx = self.long()
            if idx >= len(self.symbols):
                raise MarshalError("referencia a símbolo inválida")
            return self.symbols[idx]
        if t == ":":
            s = self.raw_string().decode("utf-8", "replace")
            self.symbols.append(s)
            return s
        if t == "I":  # símbolo con codificación (Ruby 1.9+)
            s = self.symbol()
            for _ in range(self.long()):
                self.symbol()
                self.read()
            return s
        raise MarshalError(f"se esperaba un símbolo y vino {t!r}")

    def keep(self, obj: Any) -> int:
        self.objects.append(obj)
        return len(self.objects) - 1

    def read(self) -> Any:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise MarshalError("estructura demasiado anidada")
        try:
            return self._read()
        finally:
            self.depth -= 1

    def _read(self) -> Any:
        t = chr(self.byte())
        if t == "0":
            return None
        if t == "T":
            return True
        if t == "F":
            return False
        if t == "i":
            return self.long()
        if t in (":", ";"):
            self.i -= 1
            return self.symbol()
        if t == "@":
            idx = self.long()
            if idx >= len(self.objects):
                raise MarshalError("referencia a objeto inválida")
            return self.objects[idx]
        if t == '"':
            s = _decode(self.raw_string())
            self.keep(s)
            return s
        if t == "I":  # objeto con variables extra (la codificación de un string)
            idx = len(self.objects)
            obj = self.read()
            n = self.long()
            for _ in range(n):
                self.symbol()
                self.read()
            if idx < len(self.objects):
                self.objects[idx] = obj
            return obj
        if t == "[":
            arr: list = []
            self.keep(arr)
            for _ in range(self.long()):
                arr.append(self.read())
            return arr
        if t in ("{", "}"):
            h: dict = {}
            self.keep(h)
            for _ in range(self.long()):
                k = self.read()
                v = self.read()
                try:
                    h[k] = v
                except TypeError:  # clave no hasheable (lista, dict): se guarda como texto
                    h[repr(k)] = v
            if t == "}":
                self.read()  # valor por defecto
            return h
        if t == "o":
            obj = {"__class__": self.symbol()}
            self.keep(obj)
            for _ in range(self.long()):
                name = self.symbol()
                obj[name.lstrip("@")] = self.read()
            return obj
        if t == "S":
            obj = {"__class__": self.symbol()}
            self.keep(obj)
            for _ in range(self.long()):
                obj[self.symbol()] = self.read()
            return obj
        if t == "u":  # _dump propio (Table, Color, Tone): se guardan los bytes
            cls = self.symbol()
            obj = {"__class__": cls, "__data__": self.raw_string()}
            self.keep(obj)
            return obj
        if t == "U":
            obj = {"__class__": self.symbol()}
            idx = self.keep(obj)
            obj["__data__"] = self.read()
            self.objects[idx] = obj
            return obj
        if t == "f":
            raw = self.raw_string().split(b"\0", 1)[0].decode("ascii", "replace")
            val = {"inf": float("inf"), "-inf": float("-inf"), "nan": float("nan")}.get(raw)
            if val is None:
                try:
                    val = float(raw)
                except ValueError:
                    val = 0.0
            self.keep(val)
            return val
        if t == "l":
            sign = chr(self.byte())
            n = self.long()
            val = int.from_bytes(self.bytes_(2 * n), "little")
            val = -val if sign == "-" else val
            self.keep(val)
            return val
        if t == "/":
            s = _decode(self.raw_string())
            self.byte()
            self.keep(s)
            return s
        if t in ("c", "m", "M"):
            s = self.raw_string().decode("utf-8", "replace")
            self.keep(s)
            return s
        if t == "e":  # objeto extendido con un módulo
            self.symbol()
            return self.read()
        if t == "C":  # subclase de String/Array/Hash
            self.symbol()
            return self.read()
        raise MarshalError(f"tipo de Marshal desconocido: {t!r}")


def _decode(b: bytes) -> str | bytes:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b  # datos binarios (scripts comprimidos, tablas)


def loads(data: bytes) -> Any:
    if len(data) < 2 or data[0] != 4 or data[1] > 8:
        raise MarshalError("no es un archivo Marshal de Ruby 4.x")
    r = _Reader(data)
    r.i = 2
    return r.read()


# ------------------------------------------------------ archivos empaquetados
@dataclass
class Entry:
    offset: int
    size: int
    key: int


def _next(key: int) -> int:
    return (key * 7 + 3) & 0xFFFFFFFF


def read_archive_index(f: BinaryIO) -> tuple[str, dict[str, Entry]]:
    f.seek(0)
    head = f.read(8)
    if head[:7] != b"RGSSAD\0":
        raise ArchiveError("no es un archivo RGSSAD")
    version = head[7]
    out: dict[str, Entry] = {}
    if version == 1:
        key = 0xDEADCAFE
        while True:
            raw = f.read(4)
            if len(raw) < 4:
                break
            n = struct.unpack("<I", raw)[0] ^ key
            key = _next(key)
            if n > 4096:
                raise ArchiveError("índice dañado")
            name = bytearray(f.read(n))
            for i in range(len(name)):
                name[i] ^= key & 0xFF
                key = _next(key)
            size = struct.unpack("<I", f.read(4))[0] ^ key
            key = _next(key)
            offset = f.tell()
            out[_norm(bytes(name))] = Entry(offset, size, key)
            f.seek(size, 1)
        return "RGSSAD v1", out
    if version == 3:
        key = (struct.unpack("<I", f.read(4))[0] * 9 + 3) & 0xFFFFFFFF
        while True:
            raw = f.read(16)
            if len(raw) < 16:
                break
            offset, size, fkey, n = (x ^ key for x in struct.unpack("<4I", raw))
            if offset == 0:
                break
            if n > 4096:
                raise ArchiveError("índice dañado")
            name = bytearray(f.read(n))
            for i in range(len(name)):
                name[i] ^= (key >> (8 * (i % 4))) & 0xFF
            out[_norm(bytes(name))] = Entry(offset, size, fkey)
        return "RGSSAD v3", out
    raise ArchiveError(f"versión de RGSSAD desconocida: {version}")


def read_archive_member(f: BinaryIO, e: Entry) -> bytes:
    f.seek(e.offset)
    return xor_words(f.read(e.size), e.key)


def encrypt_archive_v1(files: dict[str, bytes]) -> bytes:
    """Arma un Game.rgssad (lo usan los tests para el juego de ejemplo)."""
    key = 0xDEADCAFE
    out = bytearray(b"RGSSAD\0\x01")
    for name, data in files.items():
        nb = name.replace("/", "\\").encode("utf-8")
        out += struct.pack("<I", len(nb) ^ key)
        key = _next(key)
        for b in nb:
            out.append(b ^ (key & 0xFF))
            key = _next(key)
        out += struct.pack("<I", len(data) ^ key)
        key = _next(key)
        out += xor_words(data, key)
    return bytes(out)


def encrypt_archive_v3(files: dict[str, bytes], seed: int = 0x1234ABCD) -> bytes:
    """Arma un Game.rgss3a de VX Ace (lo usan los tests; el formato del índice es el que lee `read_archive_index`)."""
    key = (seed * 9 + 3) & 0xFFFFFFFF
    names = [n.replace("/", "\\").encode("utf-8") for n in files]
    index_size = 8 + 4 + sum(16 + len(n) for n in names) + 16
    offset = index_size
    head = bytearray(b"RGSSAD\0\x03" + struct.pack("<I", seed))
    body = bytearray()
    for i, (nb, data) in enumerate(zip(names, files.values())):
        fkey = (0x5EED0000 + i * 7919) & 0xFFFFFFFF
        head += struct.pack("<4I", offset ^ key, len(data) ^ key, fkey ^ key, len(nb) ^ key)
        head += bytes(b ^ ((key >> (8 * (j % 4))) & 0xFF) for j, b in enumerate(nb))
        body += xor_words(data, fkey)
        offset += len(data)
    head += struct.pack("<4I", 0 ^ key, 0 ^ key, 0 ^ key, 0 ^ key)
    assert len(head) == index_size
    return bytes(head + body)


def xor_words(data: bytes, key: int) -> bytes:
    """XOR por palabras (cifrar y descifrar son lo mismo)."""
    pad = (-len(data)) % 4
    words = struct.unpack(f"<{(len(data) + pad) // 4}I", data + b"\0" * pad)
    out = []
    for w in words:
        out.append(w ^ key)
        key = _next(key)
    return struct.pack(f"<{len(out)}I", *out)[: len(data)]


def _norm(name: bytes) -> str:
    return name.decode("utf-8", "replace").replace("\\", "/").lstrip("/")


# ------------------------------------------------------------ XP → forma de MV
_CAMEL = re.compile(r"_([a-z0-9])")


def _camel(name: str) -> str:
    return _CAMEL.sub(lambda mt: mt.group(1).upper(), name)


def table_data(raw: bytes) -> dict:
    """Table de RGSS (_dump): dimensiones + int16 → {"__class__", xsize, ysize, zsize, data}.

    `data` va en el mismo orden que los mapas de MV: índice = (z * ysize + y) * xsize + x.
    """
    if len(raw) < 20:
        return {"__class__": "Table", "xsize": 0, "ysize": 0, "zsize": 0, "data": []}
    _dim, xs, ys, zs, size = struct.unpack_from("<5i", raw, 0)
    size = min(size, (len(raw) - 20) // 2)
    data = list(struct.unpack_from(f"<{size}h", raw, 20))
    return {"__class__": "Table", "xsize": xs, "ysize": ys, "zsize": zs, "data": data}


def plain(obj: Any) -> Any:
    """Objetos de Ruby → dicts con claves en camelCase (como los .json de MV)."""
    if isinstance(obj, dict):
        if obj.get("__class__") == "Table" and isinstance(obj.get("__data__"), bytes):
            return table_data(obj["__data__"])
        out = {}
        for k, v in obj.items():
            if k == "__data__":
                continue
            key = _camel(k) if isinstance(k, str) and k != "__class__" else k
            out[key] = plain(v)
        return out
    if isinstance(obj, list):
        return [plain(x) for x in obj]
    if isinstance(obj, bytes):
        return obj.decode("utf-8", "replace")
    return obj


def commands_to_mv(cmds: list, version: str) -> list[dict]:
    """Comandos de evento de XP/VX → orden de parámetros de MV."""
    out: list[dict] = []
    for c in cmds or []:
        if not isinstance(c, dict):
            continue
        code, ind = c.get("code", 0), c.get("indent", 0)
        p = list(c.get("parameters") or [])
        if code == 101 and version == "XP":
            # XP: el primer renglón del mensaje viene en el 101, sin rostro
            out.append({"code": 101, "indent": ind, "parameters": ["", 0, 0, 2]})
            out.append({"code": 401, "indent": ind, "parameters": [p[0] if p else ""]})
            continue
        if code == 301 and version == "XP" and p:
            p = [0] + p  # XP: [tropa, escapar, perder]; VX, VX Ace y MV: [designación, tropa, escapar, perder]
        if version == "XP" and code in (104, 106):
            continue  # XP: 104 = opciones del cuadro de texto, 106 = esperar (en MV el 104 es "Seleccionar ítem")
        if version == "XP" and code == 105:
            # XP: "Procesar botón" guarda la tecla en una variable (en MV el 105 es texto desplazable)
            var = p[0] if p and isinstance(p[0], int) else 0
            out.append({"code": 122, "indent": ind, "parameters": [var, var, 0, 4, "Input.trigger?"]})
            continue
        if code == 122 and version in ("XP", "VX") and len(p) > 4 and p[3] >= 3:
            # XP/VX: 3 ítem, 4 actor, 5 enemigo, 6 personaje, 7 otros; VX Ace y MV: 3 = dato del juego
            if p[3] == 3:
                p = p[:3] + [3, 0, p[4]]
            elif p[3] == 7 and p[4] == 2:
                p = p[:3] + [3, 7, 2]
            else:
                p = p[:3] + [3, 99]
        out.append({"code": code, "indent": ind, "parameters": p})
    return out


def map_to_mv(m: dict, version: str) -> dict:
    events = m.get("events") or {}
    evs = events.values() if isinstance(events, dict) else events
    out_events: list = [None]
    for ev in sorted((e for e in evs if e), key=lambda e: e.get("id", 0)):
        while len(out_events) < ev.get("id", 0):
            out_events.append(None)
        out_events.append(event_to_mv(ev, version))
    m = dict(m)
    m["events"] = out_events
    return m


def page_to_mv(pg: dict, version: str) -> dict:
    pg = dict(pg)
    pg["conditions"] = pg.pop("condition", None) or pg.get("conditions") or {}
    pg["list"] = commands_to_mv(pg.get("list"), version)
    return pg


def event_to_mv(ev: dict, version: str) -> dict:
    ev = dict(ev)
    ev["pages"] = [page_to_mv(pg, version) for pg in ev.get("pages") or [] if pg]
    return ev


def table_to_mv(rows: Any) -> list:
    """`[nil, obj, obj…]` o `{id => obj}` → lista indexada por id."""
    if isinstance(rows, dict):
        items = [v for v in rows.values() if isinstance(v, dict)]
        for k, v in rows.items():
            if isinstance(v, dict) and isinstance(k, int):
                v.setdefault("id", k)
        out: list = [None]
        for v in sorted(items, key=lambda x: x.get("id", 0)):
            while len(out) < v["id"]:
                out.append(None)
            out.append(v)
        return out
    return list(rows or [])


def system_to_mv(s: dict, title: str | None) -> dict:
    s = dict(s)
    words = s.get("words") or s.get("terms") or {}  # XP: words; VX: terms; VX Ace ya trae currency_unit
    s.setdefault("currencyUnit", words.get("gold") if isinstance(words, dict) else "")
    if not s.get("gameTitle") and title:
        s["gameTitle"] = title
    s["encryptionKey"] = ""
    return s


def common_to_mv(rows: list, version: str) -> list:
    out = []
    for c in rows or []:
        if isinstance(c, dict):
            c = dict(c)
            c["list"] = commands_to_mv(c.get("list"), version)
        out.append(c)
    return out


def troops_to_mv(rows: list, version: str) -> list:
    out = []
    for t in rows or []:
        if isinstance(t, dict):
            t = dict(t)
            t["pages"] = [dict(pg, list=commands_to_mv(pg.get("list"), version))
                          for pg in t.get("pages") or [] if isinstance(pg, dict)]
        out.append(t)
    return out


def ini_title(text: str) -> str | None:
    mt = re.search(r"^\s*Title\s*=\s*(.+?)\s*$", text, re.M | re.I)
    return mt.group(1) if mt else None
