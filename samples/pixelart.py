"""Pixel art del juego de ejemplo, dibujado por código (sin imágenes de terceros).

Genera el tileset, los personajes, los rostros y los mapas (Pueblo y Bosque) que usan los demos de
XP y MZ. Todo se dibuja en tiles de 32 px; para MV/MZ se agranda ×1.5 (tiles de 48 px).
"""

from __future__ import annotations

import math
import random
import struct
import zlib

T = 32


class Img:
    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.px = bytearray(w * h * 4)

    def set(self, x: int, y: int, c: tuple) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 4
            a = c[3] if len(c) > 3 else 255
            if a == 255 or self.px[i + 3] == 0:
                self.px[i:i + 4] = bytes((c[0], c[1], c[2], a))
            else:  # mezcla simple
                k = a / 255
                for j in range(3):
                    self.px[i + j] = int(self.px[i + j] * (1 - k) + c[j] * k)
                self.px[i + 3] = max(self.px[i + 3], a)

    def rect(self, x: int, y: int, w: int, h: int, c: tuple) -> None:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.set(xx, yy, c)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, c: tuple) -> None:
        for yy in range(int(cy - ry) - 1, int(cy + ry) + 2):
            for xx in range(int(cx - rx) - 1, int(cx + rx) + 2):
                if ((xx + .5 - cx) / rx) ** 2 + ((yy + .5 - cy) / ry) ** 2 <= 1:
                    self.set(xx, yy, c)

    def circle(self, cx: float, cy: float, r: float, c: tuple) -> None:
        self.ellipse(cx, cy, r, r, c)

    def blit(self, src: "Img", dx: int, dy: int) -> None:
        for y in range(src.h):
            for x in range(src.w):
                i = (y * src.w + x) * 4
                if src.px[i + 3]:
                    self.set(dx + x, dy + y, tuple(src.px[i:i + 4]))

    def scaled(self, f: float) -> "Img":
        out = Img(round(self.w * f), round(self.h * f))
        for y in range(out.h):
            sy = min(self.h - 1, int(y / f))
            for x in range(out.w):
                sx = min(self.w - 1, int(x / f))
                i = (sy * self.w + sx) * 4
                j = (y * out.w + x) * 4
                out.px[j:j + 4] = self.px[i:i + 4]
        return out

    def png(self) -> bytes:
        raw = b"".join(b"\0" + bytes(self.px[y * self.w * 4:(y + 1) * self.w * 4]) for y in range(self.h))

        def chunk(t: bytes, d: bytes) -> bytes:
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def hexc(s: str, a: int = 255) -> tuple:
    return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16), a)


def shade(c: tuple, k: float) -> tuple:
    return tuple(max(0, min(255, int(v * k))) for v in c[:3]) + (c[3] if len(c) > 3 else 255,)


# ------------------------------------------------------------------ tiles
def _noise(img: Img, ox: int, oy: int, base: tuple, dots: list[tuple], n: int, seed: int) -> None:
    rnd = random.Random(seed)
    img.rect(ox, oy, T, T, base)
    for _ in range(n):
        c = rnd.choice(dots)
        x, y = rnd.randrange(T), rnd.randrange(T)
        img.set(ox + x, oy + y, c)
        if rnd.random() < .4:
            img.set(ox + x + 1, oy + y, c)


def _tree_canopy(img: Img, ox: int, oy: int, dark: bool) -> None:
    g = hexc("#2e6b2f") if not dark else hexc("#1f4a2a")
    hi = hexc("#4f9a45") if not dark else hexc("#2f6a3a")
    img.circle(ox + 16, oy + 22, 15, shade(g, .8))
    img.circle(ox + 16, oy + 20, 14, g)
    img.circle(ox + 11, oy + 15, 6, hi)
    img.circle(ox + 21, oy + 18, 4, hi)


TILES = [
    "vacio", "pasto", "pasto_flores", "camino", "piedra", "madera", "arena", "pasto_oscuro",
    "arbol_arriba", "arbol_abajo", "arbusto", "roca", "cerca", "flores", "cartel", "tronco",
    "techo_izq", "techo", "techo_der", "pared", "puerta", "ventana", "agua", "pozo",
    "cofre", "cofre_abierto", "portal", "portal_abierto", "arbol_osc_arriba", "arbol_osc_abajo", "hongo", "farol",
]
ID = {n: i for i, n in enumerate(TILES)}
GROUND = {"pasto", "pasto_flores", "camino", "piedra", "madera", "arena", "pasto_oscuro", "agua"}
HIGH = {"arbol_arriba", "arbol_osc_arriba", "techo_izq", "techo", "techo_der"}  # se dibujan sobre los personajes


def tileset() -> Img:
    img = Img(8 * T, 4 * T)
    for i, name in enumerate(TILES):
        ox, oy = (i % 8) * T, (i // 8) * T
        s = 1000 + i
        if name == "pasto":
            _noise(img, ox, oy, hexc("#4c9140"), [hexc("#3f7e35"), hexc("#5ea84f")], 70, s)
        elif name == "pasto_flores":
            _noise(img, ox, oy, hexc("#4c9140"), [hexc("#3f7e35"), hexc("#5ea84f")], 50, s)
            for fx, fy, c in ((6, 8, "#f4d35e"), (22, 6, "#f7f7f7"), (14, 20, "#ee6c8a"), (26, 25, "#f4d35e")):
                img.circle(ox + fx, oy + fy, 1.6, hexc(c))
        elif name == "camino":
            _noise(img, ox, oy, hexc("#c49a63"), [hexc("#a9814f"), hexc("#d6ae7a")], 60, s)
        elif name == "piedra":
            img.rect(ox, oy, T, T, hexc("#8f9196"))
            for k in range(0, T, 16):
                img.rect(ox, oy + k, T, 1, hexc("#6d6f75"))
                img.rect(ox + (8 if k % 32 else 0), oy + k, 1, 16, hexc("#6d6f75"))
                img.rect(ox + (24 if k % 32 else 16), oy + k, 1, 16, hexc("#6d6f75"))
        elif name == "madera":
            img.rect(ox, oy, T, T, hexc("#a8743f"))
            for k in range(0, T, 8):
                img.rect(ox, oy + k, T, 1, hexc("#7f5530"))
        elif name == "arena":
            _noise(img, ox, oy, hexc("#dcc58e"), [hexc("#c8b077"), hexc("#ead6a3")], 50, s)
        elif name == "pasto_oscuro":
            _noise(img, ox, oy, hexc("#2f5f2c"), [hexc("#264f24"), hexc("#3b7136")], 70, s)
        elif name == "agua":
            img.rect(ox, oy, T, T, hexc("#3f7fc4"))
            for k in range(4, T, 9):
                for x in range(4, 28):
                    img.set(ox + x, oy + k + int(1.5 * math.sin(x / 3)), hexc("#7db4e8"))
        elif name in ("arbol_arriba", "arbol_osc_arriba"):
            _tree_canopy(img, ox, oy + 12, name == "arbol_osc_arriba")
        elif name in ("arbol_abajo", "arbol_osc_abajo"):
            img.ellipse(ox + 16, oy + 28, 11, 4, (0, 0, 0, 70))
            img.rect(ox + 12, oy + 8, 8, 20, hexc("#6b4526"))
            img.rect(ox + 12, oy + 8, 3, 20, hexc("#8a5c34"))
            sub = Img(T, T * 2)
            _tree_canopy(sub, 0, 12, name == "arbol_osc_abajo")
            for y in range(0, 14):
                for x in range(T):
                    j = ((y + T) * T + x) * 4
                    if sub.px[j + 3]:
                        img.set(ox + x, oy + y, tuple(sub.px[j:j + 4]))
        elif name == "arbusto":
            img.ellipse(ox + 16, oy + 27, 12, 4, (0, 0, 0, 60))
            img.circle(ox + 16, oy + 18, 10, hexc("#2f7a35"))
            img.circle(ox + 12, oy + 14, 4, hexc("#4f9d4c"))
        elif name == "roca":
            img.ellipse(ox + 16, oy + 26, 11, 4, (0, 0, 0, 60))
            img.ellipse(ox + 16, oy + 19, 11, 9, hexc("#8a8c92"))
            img.ellipse(ox + 13, oy + 16, 5, 3, hexc("#b2b4ba"))
        elif name == "cerca":
            img.rect(ox, oy + 12, T, 3, hexc("#8b5a2b"))
            img.rect(ox, oy + 20, T, 3, hexc("#8b5a2b"))
            for x in (4, 24):
                img.rect(ox + x, oy + 8, 4, 20, hexc("#6e4420"))
        elif name == "flores":
            for fx, fy, c in ((8, 10, "#ee6c8a"), (20, 8, "#f4d35e"), (12, 22, "#b07cf0"), (24, 20, "#ee6c8a"), (5, 26, "#f7f7f7")):
                img.rect(ox + fx, oy + fy + 2, 1, 4, hexc("#2f6a2a"))
                img.circle(ox + fx, oy + fy, 2.4, hexc(c))
        elif name == "cartel":
            img.rect(ox + 14, oy + 16, 4, 14, hexc("#6e4420"))
            img.rect(ox + 5, oy + 6, 22, 12, hexc("#b9834a"))
            img.rect(ox + 8, oy + 10, 16, 1, hexc("#6e4420"))
            img.rect(ox + 8, oy + 13, 12, 1, hexc("#6e4420"))
        elif name == "tronco":
            img.ellipse(ox + 16, oy + 22, 10, 6, hexc("#6b4526"))
            img.ellipse(ox + 16, oy + 18, 10, 5, hexc("#c99a62"))
            img.ellipse(ox + 16, oy + 18, 5, 2.5, hexc("#a87a45"))
        elif name in ("techo_izq", "techo", "techo_der"):
            img.rect(ox, oy, T, T, hexc("#b4483c"))
            for k in range(3, T, 7):
                img.rect(ox, oy + k, T, 2, hexc("#8e352d"))
            if name == "techo_izq":
                img.rect(ox, oy, 4, T, hexc("#6f2620"))
            if name == "techo_der":
                img.rect(ox + T - 4, oy, 4, T, hexc("#6f2620"))
        elif name in ("pared", "puerta", "ventana"):
            img.rect(ox, oy, T, T, hexc("#e2d2ac"))
            img.rect(ox, oy, T, 3, hexc("#b8a57c"))
            img.rect(ox, oy + T - 2, T, 2, hexc("#9c8a64"))
            if name == "puerta":
                img.rect(ox + 8, oy + 8, 16, 24, hexc("#7a4a24"))
                img.rect(ox + 10, oy + 10, 12, 22, hexc("#93592c"))
                img.circle(ox + 19, oy + 21, 1.5, hexc("#f2c94c"))
            if name == "ventana":
                img.rect(ox + 7, oy + 8, 18, 14, hexc("#6e4420"))
                img.rect(ox + 9, oy + 10, 14, 10, hexc("#8fc6f0"))
                img.rect(ox + 15, oy + 10, 2, 10, hexc("#6e4420"))
        elif name == "pozo":
            img.ellipse(ox + 16, oy + 18, 14, 12, hexc("#8a8c92"))
            img.ellipse(ox + 16, oy + 18, 9, 7, hexc("#2c4a66"))
            img.ellipse(ox + 13, oy + 16, 3, 2, hexc("#5b88b5"))
        elif name in ("cofre", "cofre_abierto"):
            img.ellipse(ox + 16, oy + 28, 12, 3, (0, 0, 0, 70))
            img.rect(ox + 5, oy + 14, 22, 14, hexc("#8a5326"))
            img.rect(ox + 5, oy + 14, 22, 2, hexc("#a8682f"))
            img.rect(ox + 14, oy + 14, 4, 14, hexc("#e0b33c"))
            if name == "cofre":
                img.rect(ox + 5, oy + 8, 22, 7, hexc("#9a5e2c"))
                img.rect(ox + 14, oy + 8, 4, 7, hexc("#e0b33c"))
            else:
                img.rect(ox + 6, oy + 15, 20, 5, hexc("#2a1a10"))
                img.rect(ox + 5, oy + 3, 22, 6, hexc("#9a5e2c"))
        elif name in ("portal", "portal_abierto"):
            img.rect(ox + 2, oy + 2, 28, 30, hexc("#6f7178"))
            img.rect(ox + 2, oy + 2, 28, 3, hexc("#9a9ca3"))
            img.ellipse(ox + 16, oy + 14, 9, 9, hexc("#1b1d22") if name == "portal_abierto" else hexc("#4b3423"))
            img.rect(ox + 7, oy + 14, 18, 18, hexc("#1b1d22") if name == "portal_abierto" else hexc("#4b3423"))
            if name == "portal":
                img.rect(ox + 15, oy + 8, 2, 24, hexc("#2e2017"))
                img.circle(ox + 20, oy + 22, 1.5, hexc("#e0b33c"))
            else:
                img.circle(ox + 16, oy + 18, 4, hexc("#a689ff", 160))
        elif name == "hongo":
            img.rect(ox + 14, oy + 18, 4, 8, hexc("#efe6d2"))
            img.ellipse(ox + 16, oy + 17, 8, 5, hexc("#d0453b"))
            img.circle(ox + 13, oy + 16, 1.2, hexc("#ffffff"))
            img.circle(ox + 19, oy + 15, 1.2, hexc("#ffffff"))
        elif name == "farol":
            img.rect(ox + 15, oy + 10, 3, 20, hexc("#3a3a40"))
            img.rect(ox + 11, oy + 4, 11, 9, hexc("#3a3a40"))
            img.rect(ox + 13, oy + 6, 7, 5, hexc("#ffd27a"))
            img.circle(ox + 16, oy + 8, 9, hexc("#ffd27a", 50))
    return img


# -------------------------------------------------------------- personajes
CHARS = {
    "Leo": {"hair": "#5a3a22", "shirt": "#3f6fc4", "pants": "#2e3550", "skin": "#f2c9a0"},
    "Mara": {"hair": "#c2452f", "shirt": "#3e9a5c", "pants": "#3e9a5c", "skin": "#f5d2b0", "dress": True},
    "Anciano": {"hair": "#d8d8d8", "shirt": "#7a4fa0", "pants": "#7a4fa0", "skin": "#e8bf98", "beard": True, "dress": True},
}


def _person(img: Img, ox: int, oy: int, d: str, step: int, p: dict) -> None:
    hair, shirt, pants, skin = hexc(p["hair"]), hexc(p["shirt"]), hexc(p["pants"]), hexc(p["skin"])
    img.ellipse(ox + 16, oy + 45, 9, 3, (0, 0, 0, 70))
    # piernas
    if p.get("dress"):
        img.rect(ox + 10, oy + 32, 12, 10, shade(pants, .85))
        img.rect(ox + 11 + (step if d in "LR" else 0), oy + 41, 4, 4, hexc("#3a2a20"))
        img.rect(ox + 17 - (step if d in "LR" else 0), oy + 41, 4, 4, hexc("#3a2a20"))
    else:
        l, r = (step, -step) if d in "DU" else (step, -step)
        img.rect(ox + 11, oy + 34 + max(0, l), 4, 9 - max(0, l), pants)
        img.rect(ox + 17, oy + 34 + max(0, r), 4, 9 - max(0, r), pants)
        img.rect(ox + 11, oy + 42, 4, 3, hexc("#3a2a20"))
        img.rect(ox + 17, oy + 42, 4, 3, hexc("#3a2a20"))
    # cuerpo y brazos
    img.rect(ox + 9, oy + 22, 14, 13, shirt)
    img.rect(ox + 9, oy + 22, 14, 2, shade(shirt, 1.2))
    if d in "DU":
        img.rect(ox + 6, oy + 23 + step, 3, 10, shirt)
        img.rect(ox + 23, oy + 23 - step, 3, 10, shirt)
        img.rect(ox + 6, oy + 32 + step, 3, 2, skin)
        img.rect(ox + 23, oy + 32 - step, 3, 2, skin)
    else:
        img.rect(ox + 14 + step, oy + 23, 4, 10, shade(shirt, .85))
        img.rect(ox + 14 + step, oy + 32, 4, 2, skin)
    # cabeza
    img.circle(ox + 16, oy + 13, 10, skin)
    img.ellipse(ox + 16, oy + 8, 11, 7, hair)  # pelo arriba
    if d == "U":
        img.circle(ox + 16, oy + 12, 10, hair)
    elif d == "D":
        img.rect(ox + 6, oy + 6, 3, 10, hair)
        img.rect(ox + 23, oy + 6, 3, 10, hair)
        img.rect(ox + 11, oy + 13, 2, 3, hexc("#2a2230"))
        img.rect(ox + 19, oy + 13, 2, 3, hexc("#2a2230"))
        img.rect(ox + 9, oy + 16, 2, 1, hexc("#f08a8a"))
        img.rect(ox + 21, oy + 16, 2, 1, hexc("#f08a8a"))
    else:
        back = 22 if d == "L" else 6
        img.rect(ox + back, oy + 6, 5, 12, hair)
        eye = 9 if d == "L" else 21
        img.rect(ox + eye, oy + 13, 2, 3, hexc("#2a2230"))
    if p.get("beard") and d != "U":
        img.ellipse(ox + 16 + (0 if d == "D" else (-3 if d == "L" else 3)), oy + 20, 6, 4, hair)
    if p.get("dress") and d == "D" and not p.get("beard"):
        img.rect(ox + 9, oy + 30, 14, 4, shade(shirt, .8))


def _wolf(img: Img, ox: int, oy: int, d: str, step: int) -> None:
    fur, dark, light = hexc("#7d8494"), hexc("#555b68"), hexc("#b7bcc8")
    img.ellipse(ox + 16, oy + 44, 12, 3, (0, 0, 0, 70))
    if d in "LR":
        s = -1 if d == "L" else 1
        img.ellipse(ox + 16, oy + 32, 12, 7, fur)
        for lx, st in ((8, step), (12, -step), (20, step), (24, -step)):
            img.rect(ox + lx, oy + 36 + max(0, st), 3, 7 - max(0, st), dark)
        img.ellipse(ox + 16 - 12 * s, oy + 28, 4, 3, dark)  # cola
        hx = ox + 16 + 11 * s
        img.circle(hx, oy + 25, 7, fur)
        img.ellipse(hx + 6 * s, oy + 27, 4, 3, light)
        img.rect(hx - 4, oy + 16, 3, 5, dark)
        img.rect(hx + 1, oy + 16, 3, 5, dark)
        img.rect(hx + 2 * s, oy + 23, 2, 2, hexc("#f2d24a"))
    else:
        img.ellipse(ox + 16, oy + 33, 9, 9, fur)
        img.rect(ox + 10, oy + 38 + max(0, step), 4, 6, dark)
        img.rect(ox + 18, oy + 38 + max(0, -step), 4, 6, dark)
        img.circle(ox + 16, oy + 22, 8, fur)
        img.rect(ox + 9, oy + 12, 4, 6, dark)
        img.rect(ox + 19, oy + 12, 4, 6, dark)
        if d == "D":
            img.ellipse(ox + 16, oy + 26, 4, 3, light)
            img.rect(ox + 12, oy + 20, 2, 2, hexc("#f2d24a"))
            img.rect(ox + 18, oy + 20, 2, 2, hexc("#f2d24a"))
            img.rect(ox + 15, oy + 25, 2, 2, hexc("#22242a"))
        else:
            img.ellipse(ox + 16, oy + 40, 3, 4, dark)


DIRS = "DLRU"  # filas de la hoja: abajo, izquierda, derecha, arriba (como RPG Maker)
STEPS = (0, 1, 0, -1)


def character(name: str) -> Img:
    """Hoja de 4×4 cuadros de 32×48 (formato de XP)."""
    img = Img(4 * 32, 4 * 48)
    for r, d in enumerate(DIRS):
        for c, st in enumerate(STEPS):
            if name == "Lobo":
                _wolf(img, c * 32, r * 48, d, st)
            else:
                _person(img, c * 32, r * 48, d, st, CHARS[name])
    return img


def face(name: str) -> Img:
    """Rostro de 96×96."""
    p = CHARS[name]
    img = Img(96, 96)
    bg = {"Leo": "#2b3a5c", "Mara": "#3a2b4a", "Anciano": "#33402e"}[name]
    img.rect(0, 0, 96, 96, hexc(bg))
    for k in range(0, 96, 6):
        img.rect(0, k, 96, 1, shade(hexc(bg), 1.12))
    hair, skin, shirt = hexc(p["hair"]), hexc(p["skin"]), hexc(p["shirt"])
    img.ellipse(48, 100, 36, 22, shirt)
    if name == "Mara":
        img.ellipse(48, 52, 34, 36, hair)  # pelo largo atrás
    img.circle(48, 50, 27, skin)
    img.ellipse(48, 32, 30, 18, hair)
    img.rect(21, 30, 8, 26 if name != "Anciano" else 14, hair)
    img.rect(67, 30, 8, 26 if name != "Anciano" else 14, hair)
    for ex in (37, 59):
        img.ellipse(ex, 52, 4, 5.5, hexc("#ffffff"))
        img.ellipse(ex, 53, 2.6, 3.6, hexc("#2a2230"))
        img.set(ex - 1, 51, hexc("#ffffff"))
    img.rect(32, 43, 10, 2, shade(hair, .8))
    img.rect(54, 43, 10, 2, shade(hair, .8))
    img.ellipse(30, 61, 4, 2, hexc("#f08a8a", 160))
    img.ellipse(66, 61, 4, 2, hexc("#f08a8a", 160))
    if p.get("beard"):
        img.ellipse(48, 72, 18, 12, hair)
        img.rect(42, 66, 12, 2, hexc("#7a5a50"))
    else:
        img.rect(43, 66, 10, 2, hexc("#a04848"))
    return img


def faces_sheet() -> Img:
    """Hoja de 4×2 rostros (formato MV/MZ) en tamaño de XP: Leo, Mara, Anciano."""
    img = Img(4 * 96, 2 * 96)
    for i, n in enumerate(("Leo", "Mara", "Anciano")):
        img.blit(face(n), (i % 4) * 96, (i // 4) * 96)
    return img


def characters_sheet() -> Img:
    """Hoja de 8 personajes (formato MV/MZ: 4×2 bloques de 3×4 cuadros) en tamaño de XP."""
    img = Img(12 * 32, 8 * 48)
    for i, n in enumerate(("Leo", "Mara", "Anciano", "Lobo")):
        sheet = character(n)
        bx, by = (i % 4) * 96, (i // 4) * 192
        for r in range(4):
            for c in range(3):  # MV: 3 cuadros por dirección (paso, quieto, paso)
                src_c = (1, 0, 3)[c]
                for y in range(48):
                    for x in range(32):
                        j = ((r * 48 + y) * sheet.w + src_c * 32 + x) * 4
                        if sheet.px[j + 3]:
                            img.set(bx + c * 32 + x, by + r * 48 + y, tuple(sheet.px[j:j + 4]))
    return img


# -------------------------------------------------------------------- mapas
W, H = 20, 15

# leyenda: . pasto  , pasto con flores  = camino  ~ agua  T árbol  t árbol oscuro  b arbusto  r roca
#          f flores  c cerca  s cartel  o tronco  h hongo  l farol  d pasto oscuro  p piedra
#          casa: R techo (3 de ancho) W pared  D puerta  V ventana
PUEBLO = [
    "TTTTTTTTTTTTTTTTTTTT",
    "T..,....RRR..,...,.T",
    "T.RRR...WVW......b.T",
    "T.WVW...WDW....RRR.T",
    "T.WDW....=.....WVW.T",
    "T..=.....=.....WDW.T",
    "T..========.....=..=",
    "T..=..f..=.=====...=",
    "T..=.....=.=...l...=",
    "Tccc..,..=.=.......T",
    "T...~~~..s.=..,..b.T",
    "T..~~~~~...=.......T",
    "T.r.~~~...,=..rf...T",
    "T......,...=.......T",
    "TTTTTTTTTTTTTTTTTTTT",
]
BOSQUE = [
    "tttttttttttttttttttt",
    "tddddddddddddddddddt",
    "tdddhddd==dddtdddddt",
    "tdtddddd=dddddddhddt",
    "tddddtdd=ddrdddddtdt",
    "tdhdddd==ddddtdddddt",
    "========dddddddddddt",
    "tdddtddd==dddhdddddt",
    "tdhddddddd=ddddtdddt",
    "tddddrdddd==dddddddt",
    "tdtdddddhddddddtdddt",
    "tdddddtdddddrddddddt",
    "tddhdddddtdddddhdddt",
    "tddddddddddddddddddt",
    "tttttttttttttttttttt",
]

_SYM = {".": "pasto", ",": "pasto_flores", "=": "camino", "~": "agua", "d": "pasto_oscuro", "p": "piedra"}
_OBJ = {"b": "arbusto", "r": "roca", "f": "flores", "c": "cerca", "s": "cartel", "o": "tronco", "h": "hongo",
        "l": "farol", "W": "pared", "D": "puerta", "V": "ventana"}


def layers(rows: list[str], dark: bool) -> list[list[list[str | None]]]:
    """Tres capas (suelo, objetos, encima) con nombres de tiles."""
    base = "pasto_oscuro" if dark else "pasto"
    z0 = [[base] * W for _ in range(H)]
    z1 = [[None] * W for _ in range(H)]
    z2 = [[None] * W for _ in range(H)]
    for y, row in enumerate(rows):
        for x, ch in enumerate(row[:W]):
            if ch in _SYM:
                z0[y][x] = _SYM[ch]
            elif ch in _OBJ:
                z1[y][x] = _OBJ[ch]
            elif ch in "Tt":
                top, bottom = ("arbol_osc_arriba", "arbol_osc_abajo") if ch == "t" else ("arbol_arriba", "arbol_abajo")
                z1[y][x] = bottom
                if y > 0:
                    z2[y - 1][x] = top
            elif ch == "R":
                left = x == 0 or row[x - 1] != "R"
                right = x + 1 >= len(row) or row[x + 1] != "R"
                z2[y][x] = "techo_izq" if left else "techo_der" if right else "techo"
    return [z0, z1, z2]


def map_layers(name: str) -> list[list[list[str | None]]]:
    return layers(PUEBLO if name == "Pueblo" else BOSQUE, name != "Pueblo")


def render_map(name: str, chars: list[tuple[str, int, int, str]] = (), objs: list[tuple[str, int, int]] = ()) -> Img:
    """Dibuja un mapa entero (para la web): capas, objetos-tile y personajes (nombre, x, y, dirección)."""
    ts = tileset()
    z0, z1, z2 = map_layers(name)
    img = Img(W * T, H * T)

    def put(tname: str, x: int, y: int) -> None:
        i = ID[tname]
        sx, sy = (i % 8) * T, (i // 8) * T
        for yy in range(T):
            for xx in range(T):
                j = ((sy + yy) * ts.w + sx + xx) * 4
                if ts.px[j + 3]:
                    img.set(x * T + xx, y * T + yy, tuple(ts.px[j:j + 4]))

    for layer in (z0, z1):
        for y in range(H):
            for x in range(W):
                if layer[y][x]:
                    put(layer[y][x], x, y)
    for tname, x, y in objs:
        put(tname, x, y)
    for cname, x, y, d in sorted(chars, key=lambda c: c[2]):
        sheet = character(cname)
        r = DIRS.index(d)
        for yy in range(48):
            for xx in range(32):
                j = ((r * 48 + yy) * sheet.w + xx) * 4
                if sheet.px[j + 3]:
                    img.set(x * T + xx, y * T + T - 48 + yy, tuple(sheet.px[j:j + 4]))
    for y in range(H):
        for x in range(W):
            if z2[y][x]:
                put(z2[y][x], x, y)
    return img
