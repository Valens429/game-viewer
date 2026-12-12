"""El parche para jugar traducido: un .zip con solo los archivos nuevos o cambiados. El juego no se modifica."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

from ..loader import DirSource, GameSource
from .units import Catalog, normalize, unit_id

RENPY_FILE = "zz_gameviewer_translation.rpy"

_RENPY = '''# -*- coding: utf-8 -*-
# Traducción generada por Game Viewer. Para quitarla, borrá este archivo y su .rpyc.
init 999 python:
    gameviewer_translation = {
%s
    }
    gameviewer_previous_say = config.say_menu_text_filter
    gameviewer_previous_text = config.replace_text

    # diálogo y opciones (antes de reemplazar las [variables])
    def gameviewer_say(text):
        text = gameviewer_translation.get(text, text)
        return gameviewer_previous_say(text) if gameviewer_previous_say else text

    # nombres y textos fijos de la interfaz
    def gameviewer_text(text):
        text = gameviewer_translation.get(text, text)
        return gameviewer_previous_text(text) if gameviewer_previous_text else text

    config.say_menu_text_filter = gameviewer_say
    config.replace_text = gameviewer_text
'''

_RENPY_FONT = '''
    # letra elegida al crear el parche: reemplaza a las del juego
    for gameviewer_old in %s:
        for gameviewer_bold in (False, True):
            for gameviewer_italic in (False, True):
                config.font_replacement_map[gameviewer_old, gameviewer_bold, gameviewer_italic] = (
                    %s, gameviewer_bold, gameviewer_italic)
'''

_RENPY_SIZE = '''
    # tamaño de letra elegido al crear el parche: cambiá el número y borrá el .rpyc
    for gameviewer_font in %s:
        config.ftfont_scale[gameviewer_font] = %s
'''

_README = {
    "renpy": """Traducción para Ren'Py

1. Hacé una copia de la carpeta del juego.
2. Descomprimí este .zip dentro de la copia (la carpeta que abriste en Game Viewer).
3. Abrí el juego. Para quitar la traducción, borrá %s y su .rpyc.

Los textos de pantallas que llevan [variables] adentro pueden seguir en el idioma original.
""",
    "rpgmaker": """Traducción para RPG Maker MV/MZ

1. Hacé una copia de la carpeta del juego.
2. Descomprimí este .zip dentro de la copia (la carpeta que abriste en Game Viewer), reemplazando los archivos.
3. Abrí el juego y empezá una partida nueva (las partidas guardadas pueden conservar textos viejos).

La carpeta «originales» trae los archivos sin traducir, por si querés volver atrás.
""",
}


def game_fonts(src: GameSource) -> list[str]:
    return [f for f in src.files() if f.lower().endswith((".ttf", ".otf"))]


def _mz_advanced(data: dict) -> dict | None:
    advanced = data.get("advanced")
    return advanced if isinstance(advanced, dict) and "fontSize" in advanced else None


def resizable(src: GameSource, engine: str) -> bool:
    """Si el parche puede agrandar la letra: Ren'Py y RPG Maker MZ (MV no guarda el tamaño en sus datos)."""
    if engine == "renpy":
        return True
    try:
        return _mz_advanced(json.loads(src.read_bytes("data/System.json").decode("utf-8-sig"))) is not None
    except (OSError, KeyError, ValueError):
        return False


def _rm_size(src: GameSource, prefix: str, scale: float, out: dict[str, bytes]) -> None:
    system = "data/System.json"
    data = json.loads((out.get(prefix + system) or src.read_bytes(system)).decode("utf-8-sig"))
    advanced = _mz_advanced(data)
    if advanced is None:
        return
    advanced["fontSize"] = round(advanced["fontSize"] * scale)
    out[prefix + system] = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out[f"originales/{prefix}{system}"] = src.read_bytes(system)


def _rm_font(src: GameSource, files: list[str], prefix: str, name: str, out: dict[str, bytes]) -> None:
    """MZ guarda el nombre de la letra en System.json; MV, en fonts/gamefont.css."""
    system = "data/System.json"
    data = json.loads((out.get(prefix + system) or src.read_bytes(system)).decode("utf-8-sig"))
    advanced = data.get("advanced")
    if isinstance(advanced, dict) and "mainFontFilename" in advanced:
        advanced["mainFontFilename"] = name
        out[prefix + system] = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        out[f"originales/{prefix}{system}"] = src.read_bytes(system)
        return
    css = "fonts/gamefont.css"
    if css not in files:
        raise ValueError("No sé cómo cambiar la letra de este juego: armá el parche con la letra original")
    old = src.read_bytes(css)

    def swap(block: re.Match) -> str:
        if not re.search(r"font-family\s*:\s*['\"]?GameFont\b", block.group(0)):
            return block.group(0)
        return re.sub(r"src\s*:[^;}]*", f'src: url("{name}")', block.group(0))

    out[prefix + css] = re.sub(r"@font-face\s*{[^}]*}", swap, old.decode("utf-8-sig", "replace")).encode("utf-8")
    out[f"originales/{prefix}{css}"] = old


def _prefix(src: GameSource) -> str:
    """Dónde está la carpeta del juego dentro de lo que la persona abrió (ahí se descomprime el parche)."""
    if isinstance(src, DirSource):
        inside = src.game_dir.relative_to(src.root).as_posix() if src.game_dir != src.root else ""
        return f"{inside}/" if inside else ""
    prefix = getattr(src, "prefix", None)
    if prefix is None:
        raise ValueError("El parche solo se puede armar desde la carpeta del juego")
    # en el navegador las rutas empiezan con el nombre de la carpeta elegida, que no va dentro del parche
    return prefix.partition("/")[2] if getattr(src, "in_folder", False) else prefix


def build_patch(src: GameSource, cat: Catalog, table: dict[str, str],
                font: tuple[str, bytes | None] | None = None, scale: float = 1.0) -> bytes:
    """`table`: id del texto → traducción (solo las que no tienen problemas).
    `font`: (nombre de archivo, contenido) de la letra elegida; sin contenido = una que el motor ya trae."""
    files = src.files()
    prefix = _prefix(src)
    out: dict[str, bytes] = {}

    if cat.engine == "renpy":
        entries = "\n".join(
            f"        u{json.dumps(u.source, ensure_ascii=False)}: u{json.dumps(table[u.id], ensure_ascii=False)},"
            for u in cat.units.values() if u.id in table)
        script = _RENPY % entries
        old = {"DejaVuSans.ttf", *game_fonts(src)}
        old |= {f.rsplit("/", 1)[-1] for f in old}
        if scale != 1:
            script += _RENPY_SIZE % (json.dumps(sorted([font[0]] if font else old), ensure_ascii=False), round(scale, 2))
        if font:
            name, raw = font
            script += _RENPY_FONT % (json.dumps(sorted(old - {name}), ensure_ascii=False), json.dumps(name))
            if raw:
                out[prefix + name] = raw
        out[prefix + RENPY_FILE] = script.encode("utf-8")
        readme = _README["renpy"] % (prefix + RENPY_FILE)
    else:
        from .extract_rpgmaker import walk

        def text(value, kind, rel, speaker=None):
            target = table.get(unit_id(value))
            return value if target is None or target == normalize(value) else target

        for rel, data, changed in walk(src, files, text, []):
            if changed:
                out[prefix + rel] = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                out[f"originales/{prefix}{rel}"] = src.read_bytes(rel)
        if font and font[1]:
            _rm_font(src, files, prefix, font[0], out)
            out[f"{prefix}fonts/{font[0]}"] = font[1]
        if scale != 1:
            _rm_size(src, prefix, scale, out)
        readme = _README["rpgmaker"]

    if not out:
        raise ValueError("La traducción no cambia ningún texto del juego")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("LEEME.txt", readme.replace("\n", "\r\n"))
        for name, data in out.items():
            zf.writestr(name, data)
    return buf.getvalue()
