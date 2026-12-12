"""Tipografías para el parche: muchas letras de juegos no traen tildes ni eñes, y el motor deja un hueco.

Solo se lee lo necesario de un .ttf/.otf: qué caracteres cubre (tabla `cmap`) y cómo se llama (tabla `name`).
"""

from __future__ import annotations

import io
import os
import struct
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO

SAMPLES = {"es": "áéíóúüñÁÉÍÓÚÑ¿¡", "pt": "áàâãçéêíóôõúÁÃÇÉ", "fr": "àâçéèêëîïôùûœÉÀÇ", "it": "àèéìòùÈ",
           "de": "äöüßÄÖÜ", "ru": "абвгдежяАЯ", "ja": "あいうえおアイウ日本", "ko": "가나다한글", "zh": "中文的是"}


def _table(f: BinaryIO, tables: dict, tag: bytes) -> bytes:
    offset, length = tables[tag]
    if length > 8_000_000:
        raise ValueError("tabla demasiado grande")
    f.seek(offset)
    return f.read(length)


def _cmap(data: bytes) -> set[int]:
    out: set[int] = set()
    for i in range(struct.unpack_from(">H", data, 2)[0]):
        offset = struct.unpack_from(">I", data, 8 + 8 * i)[0]
        fmt = struct.unpack_from(">H", data, offset)[0]
        if fmt == 4:
            n = struct.unpack_from(">H", data, offset + 6)[0] // 2
            ends = offset + 14
            starts = ends + 2 * n + 2
            deltas = starts + 2 * n
            ranges = deltas + 2 * n
            for s in range(n):
                end = struct.unpack_from(">H", data, ends + 2 * s)[0]
                start = struct.unpack_from(">H", data, starts + 2 * s)[0]
                delta = struct.unpack_from(">H", data, deltas + 2 * s)[0]
                rng = struct.unpack_from(">H", data, ranges + 2 * s)[0]
                for c in range(start, min(end, 0xFFFE) + 1):
                    if rng:
                        glyph = struct.unpack_from(">H", data, ranges + 2 * s + rng + 2 * (c - start))[0]
                        if glyph:
                            out.add(c)
                    elif (c + delta) & 0xFFFF:
                        out.add(c)
        elif fmt == 12:
            for g in range(min(struct.unpack_from(">I", data, offset + 12)[0], 20000)):
                start, end = struct.unpack_from(">II", data, offset + 16 + 12 * g)
                out.update(range(start, min(end, 0x10FFFF) + 1))
    return out


def _name(data: bytes) -> str:
    _, count, strings = struct.unpack_from(">HHH", data)
    found: dict[int, str] = {}
    for i in range(count):
        platform, _, language, name_id, length, offset = struct.unpack_from(">6H", data, 6 + 12 * i)
        if name_id == 4 and platform in (1, 3):  # nombre completo
            raw = data[strings + offset:strings + offset + length]
            text = raw.decode("utf-16-be" if platform == 3 else "latin-1", "replace")
            found[2 if platform == 3 and language == 0x409 else platform == 3] = text
    return found[max(found)] if found else ""


def _read(f: BinaryIO) -> tuple[str, set[int]]:
    try:
        head = f.read(12)
        if head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            raise ValueError("no es una fuente")
        tables = {}
        for _ in range(struct.unpack_from(">H", head, 4)[0]):
            tag, _, offset, length = struct.unpack(">4sIII", f.read(16))
            tables[tag] = (offset, length)
        chars = _cmap(_table(f, tables, b"cmap"))
        name = _name(_table(f, tables, b"name")) if b"name" in tables else ""
    except (struct.error, KeyError, IndexError, OSError) as exc:
        raise ValueError("no es una fuente") from exc
    return name, chars


def read(data: bytes) -> tuple[str, set[int]]:
    """(nombre, caracteres que dibuja). ValueError si no es un .ttf/.otf."""
    return _read(io.BytesIO(data))


def missing(chars: set[int], text: str) -> list[str]:
    return sorted({c for c in text if not c.isspace() and c.isprintable() and ord(c) not in chars})


def _folders() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA")
    folders = [Path(os.environ.get("WINDIR", "C:/Windows"), "Fonts")]
    if local:
        folders.append(Path(local, "Microsoft", "Windows", "Fonts"))
    return [f for f in folders if f.is_dir()]


@lru_cache(maxsize=1)
def system_fonts() -> dict[str, tuple[str, Path]]:
    """archivo → (nombre, ruta) de las fuentes instaladas que se pueden usar."""
    out = {}
    for folder in _folders():
        for path in folder.iterdir():
            if path.suffix.lower() not in (".ttf", ".otf"):
                continue
            try:
                with path.open("rb") as f:
                    name, chars = _read(f)
            except (ValueError, OSError):
                continue
            if ord("a") in chars:  # fuera las de símbolos
                out[path.name.lower()] = (name or path.stem, path)
    return dict(sorted(out.items(), key=lambda kv: kv[1][0].lower()))
