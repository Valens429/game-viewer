"""Genera samples/cf_demo/: un juego de Clickteam Fusion mínimo (un `.ccn` Unicode, build 292), para tests.

No hace falta Fusion: el archivo se escribe acá con la misma estructura que el de un juego publicado
(chunks comprimidos y cifrados con RC4, un banco de imágenes con las dos disposiciones que existen).

    python samples/build_cf_demo.py
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "core"))

from rmview.cfwin import rc4  # noqa: E402

OUT = HERE / "cf_demo"
NAME = "Demo Fusion"
EDITOR = r"C:\Proyectos\demo\Demo Fusion.mfa"
KEY = (NAME + EDITOR).encode("utf-8")


def u16s(text: str) -> bytes:
    return text.encode("utf-16le") + b"\0\0"


def chunk(cid: int, flags: int, body: bytes) -> bytes:
    if flags == 1:
        z = zlib.compress(body)
        body = struct.pack("<II", len(body), len(z)) + z
    elif flags == 3:
        z = zlib.compress(body)
        body = struct.pack("<I", len(body)) + rc4(KEY, struct.pack("<I", len(z)) + z)
    return struct.pack("<HHI", cid, flags, len(body)) + body


def lz4_literals(data: bytes) -> bytes:
    """Bloque LZ4 válido que solo trae literales (suficiente para probar el lector)."""
    n = len(data)
    out = bytearray([min(n, 15) << 4])
    if n >= 15:
        n -= 15
        while n >= 255:
            out.append(255)
            n -= 255
        out.append(n)
    return bytes(out) + data


def image_a(handle: int, w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    """Disposición con zlib: handle, tamaño, tamaño comprimido, zlib(checksum, refs, tamaño, cabecera, píxeles BGR)."""
    px = bytes((rgb[2], rgb[1], rgb[0])) * (w * h)
    body = struct.pack("<III", 0x1234, 1, len(px)) + struct.pack("<HHBBHHHHHBBBB", w, h, 4, 0, 0, 0, 0, 0, 0, 255, 0, 255, 0) + px
    z = zlib.compress(body)
    return struct.pack("<III", handle, len(body), len(z)) + z


def image_b(handle: int, w: int, h: int, bgra: tuple[int, int, int, int]) -> bytes:
    """Disposición sin comprimir de la 2.5 reciente: handle, -1, checksum, refs, tamaño y 32 bits con LZ4."""
    px = bytes(bgra) * (w * h)
    payload = struct.pack("<I", len(px)) + lz4_literals(px)
    head = struct.pack("<HHBBHHHHHBBBB", w, h, 8, 0x88, 0, 0, 0, 0, 0, 255, 0, 255, 0)
    return struct.pack("<IIIII", handle, 0xFFFFFFFF, 0x4321, 1, len(payload)) + head + payload


def frame(name: str, w: int, h: int, instances: int) -> bytes:
    subs = (chunk(0x3334, 3, struct.pack("<IIBBBBI", w, h, 0, 64, 128, 0, 0))
            + chunk(0x3335, 1, u16s(name))
            + chunk(0x3338, 3, struct.pack("<I", instances) + bytes(20 * instances))
            + chunk(C_LAST, 0, b""))
    return chunk(0x3333, 0, subs)


C_LAST = 0x7F7F


def build() -> bytes:
    header = struct.pack("<IHHHHHH", 0x70, 0xA481, 0x0A30, 4, 0xC081, 320, 240) + bytes(0x70 - 16)
    bank = struct.pack("<I", 3) + image_a(1, 4, 4, (255, 0, 0)) + image_b(5, 2, 2, (0, 0, 255, 255)) + image_a(9, 3, 1, (0, 255, 0))
    body = (chunk(0x2223, 1, header)
            + chunk(0x2224, 1, u16s(NAME))
            + chunk(0x2225, 1, u16s("Autor de prueba"))
            + chunk(0x222E, 1, u16s(EDITOR))
            + chunk(0x2237, 3, b"\x01\x02\x03\x04\x05\x06\x07\x08")
            + frame("Intro", 320, 240, 2)
            + frame("Nivel 1", 640, 480, 5)
            + chunk(0x6666, 0, bank)
            + chunk(C_LAST, 0, b""))
    return b"PAMU" + struct.pack("<HHII", 0x0302, 0, 3, 292) + body


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    (OUT / "demo.ccn").write_bytes(build())
    print(f"Escrito {OUT / 'demo.ccn'}")
