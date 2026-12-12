"""Textos a traducir. Cada texto distinto aparece una sola vez, aunque se repita en el juego."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field

from .protect import has_words


def normalize(source: str) -> str:
    return source.replace("\r\n", "\n")


def unit_id(source: str) -> str:
    return hashlib.sha1(normalize(source).encode("utf-8", "surrogatepass")).hexdigest()[:16]


@dataclass
class Unit:
    id: str
    source: str
    kind: str  # dialogo | opcion | nombre | descripcion | interfaz
    file: str
    speaker: str | None = None
    count: int = 1


@dataclass
class Catalog:
    engine: str
    units: dict[str, Unit] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def add(self, source, kind: str, file: str, speaker: str | None = None) -> None:
        if not isinstance(source, str):
            return
        source = normalize(source)
        if not has_words(source, self.engine):
            return
        uid = unit_id(source)
        unit = self.units.get(uid)
        if unit:
            unit.count += 1
        else:
            self.units[uid] = Unit(uid, source, kind, file, speaker)

    def rows(self) -> list[dict]:
        return [asdict(u) for u in self.units.values()]
