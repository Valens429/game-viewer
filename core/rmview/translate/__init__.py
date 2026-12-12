"""Traducción de juegos (Ren'Py y RPG Maker MV/MZ). Los archivos del juego solo se leen; nunca se ejecuta su código."""

from __future__ import annotations

from ..loader import GameSource
from .units import Catalog, Unit

__all__ = ["Catalog", "Unit", "Unsupported", "extract"]


class Unsupported(ValueError):
    pass


def extract(src: GameSource) -> Catalog:
    files = src.files()  # también detecta el motor
    cat = Catalog(src.engine)
    if src.engine == "renpy":
        from .extract_renpy import extract_renpy

        extract_renpy(src, files, cat)
    elif src.engine == "rpgmaker":
        from .extract_rpgmaker import extract_rpgmaker

        extract_rpgmaker(src, files, cat)
    else:
        raise Unsupported("La traducción solo está disponible para Ren'Py y RPG Maker MV/MZ")
    return cat
