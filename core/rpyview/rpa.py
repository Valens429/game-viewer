"""Lectura de archivos empaquetados .rpa (RPA-2.0, RPA-3.0, RPA-3.2).

Formato: una primera línea de texto `RPA-3.0 <offset hex> <clave hex>`.
En `offset` hay un índice (pickle comprimido con zlib) que dice, para cada
archivo, dónde empieza y cuánto mide. En 3.x esos números están ofuscados
con un XOR con la clave.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import BinaryIO

from .safepickle import loads_data


class RpaError(Exception):
    pass


@dataclass
class Entry:
    offset: int
    length: int
    prefix: bytes


def read_index(f: BinaryIO) -> tuple[str, dict[str, Entry]]:
    f.seek(0)
    header = f.readline(512)
    try:
        parts = header.decode("latin-1").split()
    except UnicodeDecodeError:
        parts = []
    if not parts:
        raise RpaError("Archivo vacío o sin cabecera")
    version = parts[0]
    try:
        if version == "RPA-3.0":
            offset = int(parts[1], 16)
            key: int | None = 0
            for p in parts[2:]:
                key ^= int(p, 16)
        elif version == "RPA-3.2":
            offset = int(parts[1], 16)
            key = 0
            for p in parts[3:]:
                key ^= int(p, 16)
        elif version == "RPA-2.0":
            offset = int(parts[1], 16)
            key = None
        else:
            raise RpaError(f"Formato de archivo no soportado ({version[:24]!r}); puede estar modificado por el juego")
    except (IndexError, ValueError) as exc:
        raise RpaError(f"Cabecera inválida: {exc}") from exc

    f.seek(offset)
    try:
        raw = zlib.decompress(f.read())
    except zlib.error as exc:
        raise RpaError(f"No se pudo descomprimir el índice: {exc}") from exc
    try:
        index = loads_data(raw)
    except Exception as exc:
        raise RpaError(f"Índice ilegible: {exc}") from exc
    if not isinstance(index, dict):
        raise RpaError("El índice no tiene el formato esperado")

    out: dict[str, Entry] = {}
    for name, entries in index.items():
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        if isinstance(name, str):
            name = name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        if not isinstance(name, str) or not entries:
            continue
        e = entries[0]
        try:
            off, length = int(e[0]), int(e[1])
            prefix = e[2] if len(e) > 2 else b""
        except (TypeError, ValueError, IndexError):
            continue
        if isinstance(prefix, str):
            prefix = prefix.encode("utf-8", "surrogateescape")
        if key is not None:
            off ^= key
            length ^= key
        out[name.replace("\\", "/").lstrip("/")] = Entry(off, length, bytes(prefix or b""))
    return version, out


def read_member(f: BinaryIO, entry: Entry) -> bytes:
    f.seek(entry.offset)
    return entry.prefix + f.read(max(0, entry.length - len(entry.prefix)))
