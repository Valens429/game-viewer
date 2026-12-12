"""Datos para mostrar cómo va a quedar el texto: medidas del cuadro de diálogo y la letra del juego."""

from __future__ import annotations

import json
import re

from ..loader import GameSource


def _read(src: GameSource, rel: str) -> str:
    try:
        return src.read_bytes(rel).decode("utf-8-sig", "replace")
    except (OSError, KeyError):
        return ""


def _find(pattern: str, text: str, default: int) -> int:
    found = re.search(pattern, text)
    return int(found.group(1)) if found else default


def view(src: GameSource, engine: str) -> tuple[dict, str | None]:
    """(medidas en píxeles del juego, archivo de la letra del juego si se conoce)."""
    files = src.files()
    if engine == "renpy":
        # si el juego no trae gui.rpy legible, se usan las medidas de la plantilla de Ren'Py
        gui = next((_read(src, f) for f in files if f.rsplit("/", 1)[-1] == "gui.rpy"), "")
        width = _find(r"gui\.init\(\s*(\d+)", gui, 1920)
        height = _find(r"gui\.init\(\s*\d+\s*,\s*(\d+)", gui, width * 9 // 16)
        size = _find(r"gui\.text_size\s*=\s*(?:gui\.scale\()?\s*(\d+)", gui, round(width * 33 / 1920))
        line = _find(r"gui\.dialogue_width\s*=\s*(?:gui\.scale\()?\s*(\d+)", gui, round(width * 1116 / 1920))
        named = re.search(r"gui\.text_font\s*=\s*['\"]([^'\"]+)['\"]", gui)
        fonts = [f for f in files if f.lower().endswith((".ttf", ".otf"))]
        wanted = named.group(1) if named else None
        font = next((f for f in fonts if wanted and f.endswith(wanted)), None) or next(
            (f for f in fonts if not f.startswith("tl/") and "DejaVu" not in f), None)
        return {"width": width, "height": height, "size": size, "line": line,
                "box": round(height * 0.18), "leading": 1.2}, font
    try:
        advanced = json.loads(_read(src, "data/System.json")).get("advanced") or {}
    except ValueError:
        advanced = {}
    width = advanced.get("screenWidth", 816)
    font = f"fonts/{advanced['mainFontFilename']}" if advanced.get("mainFontFilename") else "fonts/mplus-1m-regular.ttf"
    return {"width": width, "height": advanced.get("screenHeight", 624), "size": advanced.get("fontSize", 28),
            "line": advanced.get("uiAreaWidth", width) - 36, "box": 144, "leading": 1.33}, font if font in files else None


def sample(sources_and_targets: list[tuple[str, str]]) -> str:
    """La traducción más larga, sin códigos: si esa entra en el cuadro, entran todas."""
    clean = (re.sub(r"\{[^{}]*\}|\\[A-Za-z]+(\[[^\]]*\])?|\\\S", "", t).strip() for _, t in sources_and_targets)
    return max((t for t in clean if len(t) <= 300), key=len, default="")
