"""Acceso a los archivos de un juego: carpeta o .zip, incluyendo lo que hay
dentro de los archivos .rpa.

Los .zip y los .rpa se leen en memoria, sin extraer nada al disco.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from . import rpa

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".bmp", ".svg"}
AUDIO_EXT = {".ogg", ".mp3", ".wav", ".opus", ".flac", ".m4a"}
VIDEO_EXT = {".webm", ".mp4", ".ogv", ".mkv", ".avi", ".mpg"}
FONT_EXT = {".ttf", ".otf", ".ttc"}
# `tl/` (traducciones) no se saltea: el análisis la trata aparte.
SKIP_DIRS = {"cache", "saves", "__pycache__", ".git"}


def _skip(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if not parts or ".." in parts:
        return True
    return any(p in SKIP_DIRS for p in parts[:-1]) or parts[0] == "renpy"


class GameSource:
    """Archivos del juego, relativos a la carpeta `game/`.

    Las subclases implementan cómo leer los archivos sueltos (`_loose_*`).
    Esta clase agrega encima el contenido de los .rpa.
    """

    name: str
    origin: str

    def __init__(self) -> None:
        self._all: list[str] | None = None
        self._archived: dict[str, tuple[str, rpa.Entry]] = {}
        self.archives: list[dict] = []
        self.archive_warnings: list[dict] = []

    # --- a implementar ---
    def _loose_files(self) -> list[str]:
        raise NotImplementedError

    def _open_loose(self, rel: str) -> BinaryIO:
        raise NotImplementedError

    def _loose_size(self, rel: str) -> int:
        return 0

    # --- API ---
    def files(self) -> list[str]:
        if self._all is None:
            loose = self._loose_files()
            loose_set = set(loose)
            for arc in [f for f in loose if f.lower().endswith(".rpa")]:
                try:
                    with self._open_loose(arc) as fh:
                        version, index = rpa.read_index(fh)
                except (rpa.RpaError, OSError) as exc:
                    self.archive_warnings.append({
                        "level": "error", "file": arc, "line": None,
                        "message": f"No se pudo abrir el archivo {arc}: {exc}",
                    })
                    self.archives.append({"path": arc, "version": None, "files": 0, "ok": False})
                    continue
                count = 0
                for name, entry in index.items():
                    if _skip(name) or name in loose_set or name in self._archived:
                        continue
                    self._archived[name] = (arc, entry)
                    count += 1
                self.archives.append({"path": arc, "version": version, "files": count, "ok": True})
            self._all = sorted(loose_set | set(self._archived))
        return self._all

    def archived_in(self, rel: str) -> str | None:
        hit = self._archived.get(rel)
        return hit[0] if hit else None

    def read_bytes(self, rel: str) -> bytes:
        hit = self._archived.get(rel)
        if hit:
            arc, entry = hit
            with self._open_loose(arc) as fh:
                return rpa.read_member(fh, entry)
        with self._open_loose(rel) as fh:
            return fh.read()

    def read_text(self, rel: str) -> tuple[str, str | None]:
        data = self.read_bytes(rel)
        try:
            return data.decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return data.decode("latin-1"), "El archivo no está en UTF-8; se leyó como latin-1"

    def size(self, rel: str) -> int:
        hit = self._archived.get(rel)
        if hit:
            return hit[1].length
        return self._loose_size(rel)

    def close(self) -> None:
        pass


class DirSource(GameSource):
    def __init__(self, root: Path, game_dir: Path):
        super().__init__()
        self.root = root
        self.game_dir = game_dir
        self.name = root.name if game_dir != root else (root.parent.name if root.name == "game" else root.name)
        self.origin = str(root)

    def _loose_files(self) -> list[str]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.game_dir):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                rel = Path(dirpath, fn).relative_to(self.game_dir).as_posix()
                if not _skip(rel):
                    out.append(rel)
        return sorted(out)

    def _open_loose(self, rel: str) -> BinaryIO:
        return open(self.game_dir / rel, "rb")

    def _loose_size(self, rel: str) -> int:
        try:
            return (self.game_dir / rel).stat().st_size
        except OSError:
            return 0


class ZipSource(GameSource):
    def __init__(self, path: Path, display_name: str | None = None):
        super().__init__()
        self.zf = zipfile.ZipFile(path)
        self.origin = display_name or path.name
        names = [n for n in self.zf.namelist() if not n.endswith("/")]
        self.prefix = _zip_game_prefix(names)
        base = PurePosixPath(self.prefix.rstrip("/")) if self.prefix else None
        if base and base.name == "game" and base.parent.name:
            self.name = base.parent.name
        elif base:
            self.name = base.name
        else:
            self.name = Path(self.origin).stem
        self._map: dict[str, str] = {}
        for n in names:
            if n.startswith(self.prefix):
                rel = n[len(self.prefix):]
                if rel and not _skip(rel):
                    self._map[rel] = n

    def _loose_files(self) -> list[str]:
        return sorted(self._map)

    def _open_loose(self, rel: str) -> BinaryIO:
        return self.zf.open(self._map[rel])  # type: ignore[return-value]

    def _loose_size(self, rel: str) -> int:
        return self.zf.getinfo(self._map[rel]).file_size

    def close(self) -> None:
        self.zf.close()


def _zip_game_prefix(names: list[str]) -> str:
    """Busca la carpeta `game/` dentro del zip (puede estar anidada)."""
    candidates = set()
    for n in names:
        parts = n.split("/")
        for i, p in enumerate(parts[:-1]):
            if p == "game" and i <= 3:
                candidates.add("/".join(parts[: i + 1]) + "/")
                break
    if candidates:
        return min(candidates, key=len)
    script_dirs = {n.rsplit("/", 1)[0] + "/" if "/" in n else "" for n in names
                   if n.endswith((".rpy", ".rpyc", ".rpa"))}
    if not script_dirs:
        return ""
    return min(script_dirs, key=len)


def open_game(path: str | os.PathLike, display_name: str | None = None) -> GameSource:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"No existe: {p}")
    if p.is_file():
        if zipfile.is_zipfile(p):
            return ZipSource(p, display_name)
        if p.suffix in (".rpy", ".rpyc", ".rpa"):
            return DirSource(p.parent, p.parent)
        raise ValueError("El archivo no es un .zip ni un script de Ren'Py")
    if (p / "game").is_dir():
        return DirSource(p, p / "game")
    return DirSource(p, p)


def classify(rel: str) -> str:
    ext = PurePosixPath(rel).suffix.lower()
    if ext == ".rpy":
        return "rpy"
    if ext == ".rpyc":
        return "rpyc"
    if ext == ".rpa":
        return "rpa"
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in VIDEO_EXT:
        return "video"
    if ext in FONT_EXT:
        return "font"
    return "other"
