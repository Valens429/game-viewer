"""Traducciones guardadas por juego (no por análisis: sobreviven a volver a analizarlo)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


class Store:
    def __init__(self, folder: Path, engine: str, game: str, lang: str = "es"):
        key = hashlib.sha1(f"{engine}|{os.path.normcase(game)}".encode("utf-8", "surrogatepass")).hexdigest()[:16]
        self.path = folder / (f"{key}.json" if lang == "es" else f"{key}-{lang}.json")

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def load(self) -> dict[str, str]:
        """id del texto → traducción."""
        return self._read().get("translations", {})

    def glossary(self) -> dict[str, str]:
        """término → cómo se traduce (un nombre fijo se traduce como él mismo)."""
        return self._read().get("glossary", {})

    def font(self) -> dict | None:
        """{"id": "dejavu" | "system:archivo" | "file", "name": ..., "path": ...} o None (la del juego)."""
        return self._read().get("font")

    def save_font(self, font: dict | None) -> None:
        self._write(dict(self._read(), font=font))

    def font_scale(self) -> float:
        """Cuánto agrandar la letra en el parche (1 = como está)."""
        return self._read().get("font_scale", 1.0)

    def save_font_scale(self, scale: float) -> None:
        self._write(dict(self._read(), font_scale=scale))

    def save(self, translations: dict[str, str]) -> None:
        self._write(dict(self._read(), translations=translations))

    def save_glossary(self, glossary: dict[str, str]) -> None:
        self._write(dict(self._read(), glossary=glossary))

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(data, version=1), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # nunca deja el archivo a medias
