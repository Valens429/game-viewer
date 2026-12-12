"""Clickteam Fusion: los eventos de un frame (chunk 0x333D), leídos como grupos de condiciones y acciones.

El chunk es una lista de secciones con firma de 4 letras: `ER>>` (cabecera), `ERop` (opciones), `ERes`, `ERev`
(los grupos de eventos) y `<<ER` al final. Cada grupo trae sus condiciones y sus acciones, y cada una sus parámetros:

    grupo:      tamaño i16 (negativo) | condiciones u8 | acciones u8 | flags u16 | 10 bytes más
    condición:  tamaño u16 | tipo de objeto i16 | número i16 | objeto u16 | lista u16 | flags u8 | flags2 u8
                | parámetros u8 | defType u8 | identificador i16 | parámetros…
    acción:     igual, pero sin el identificador (14 bytes de cabecera)
    parámetro:  tamaño u16 | código i16 | datos

Solo se leen datos: nada del juego se ejecuta.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

# códigos de parámetro que importan para seguir el flujo
P_OBJECT, P_TIME, P_SHORT, P_EXPRESSION, P_COMPARISON, P_COLOR, P_FRAME = 1, 2, 3, 22, 23, 24, 26


@dataclass
class Param:
    code: int
    data: bytes = field(repr=False)


@dataclass
class Item:
    """Una condición o una acción."""
    type: int  # tipo de objeto (negativo: sistema)
    num: int  # cuál es, dentro de ese tipo
    obj: int  # objeto al que se aplica (posición en la lista de objetos del frame)
    obj_list: int
    flags: int
    params: list[Param]
    ident: int = 0  # solo condiciones
    negated: bool = False


@dataclass
class Group:
    conditions: list[Item]
    actions: list[Item]
    flags: int = 0


def _params(data: bytes, pos: int, count: int, end: int) -> list[Param]:
    out = []
    for _ in range(count):
        if pos + 4 > end:
            break
        size, code = struct.unpack_from("<Hh", data, pos)
        if size < 4:
            break
        out.append(Param(code, data[pos + 4:pos + size]))
        pos += size
    return out


def parse_events(data: bytes) -> list[Group]:
    """Los grupos de eventos de un frame."""
    i = data.find(b"ERev")
    if i < 0:
        return []
    size = struct.unpack_from("<I", data, i + 4)[0]
    pos, end = i + 8, min(len(data), i + 8 + size)
    groups: list[Group] = []
    while pos + 16 <= end:
        gsize, ncond, nact, flags = struct.unpack_from("<hBBH", data, pos)
        gsize = abs(gsize)
        if gsize < 16:
            break
        gend = pos + gsize
        p = pos + 16
        conds, acts = [], []
        for n, lst, is_cond in ((ncond, conds, True), (nact, acts, False)):
            for _ in range(n):
                if p + 14 > gend:
                    break
                isize, typ, num, obj, olist, fl, fl2, npar, _def = struct.unpack_from("<HhhHhBBBB", data, p)
                head = 16 if is_cond else 14
                ident = struct.unpack_from("<h", data, p + 14)[0] if is_cond and p + 16 <= gend else 0
                lst.append(Item(typ, num, obj, olist, fl, _params(data, p + head, npar, min(gend, p + isize)), ident,
                                is_cond and bool(fl2 & 1)))
                if isize < head:
                    break
                p += isize
        groups.append(Group(conds, acts, flags))
        pos = gend
    return groups


def expression(data: bytes, unicode: bool = True) -> tuple[int, list[tuple]]:
    """Una expresión (parámetros 22, 23, 45…): `(operador, elementos)`.

    Empieza con un `u16` (en las comparaciones, cuál: 0 =, 1 ≠, 2 ≤, 3 <, 4 ≥, 5 >) y sigue una lista de elementos
    `tipo i16 | número i16 | tamaño u16 | datos`, que termina en `tipo 0, número 0`. Las constantes son el tipo -1:
    número 0 es un entero y número 3 un texto. Cada elemento se devuelve como `(tipo, número, valor)`."""
    out = []
    if len(data) < 2:
        return 0, out
    op = struct.unpack_from("<H", data)[0]
    pos = 2
    while pos + 4 <= len(data):
        typ, num = struct.unpack_from("<hh", data, pos)
        if typ == 0 and num == 0:
            break
        if pos + 6 > len(data):
            break
        size = struct.unpack_from("<H", data, pos + 4)[0]
        body = data[pos + 6:pos + size] if size >= 6 else b""
        value: object = body
        if typ == -1 and num == 0 and len(body) >= 4:
            value = struct.unpack_from("<i", body)[0]
        elif typ == -1 and num == 3:
            text = body.decode("utf-16le", "replace") if unicode else body.decode("cp1252", "replace")
            value = text.split("\0", 1)[0]
        out.append((typ, num, value))
        if size < 6:
            break
        pos += size
    return op, out
