"""Acceso a los archivos de un juego: carpeta o .zip.

- RPG Maker MV/MZ: la carpeta que tiene `data/System.json` (en MV publicado, dentro de `www/`).
  Las imágenes y el audio cifrados (`.rpgmvp`, `.png_`, `.rpgmvo`, `.ogg_`…) se muestran con su
  nombre real (`x.png`) y se descifran en memoria al leerlos.
- RPG Maker XP / VX / VX Ace: la carpeta del `Game.exe`, con `Data/*.rxdata` (o `.rvdata`, `.rvdata2`)
  sueltos o dentro de `Game.rgssad` / `.rgss2a` / `.rgss3a`, que se leen y descifran en memoria.
- Ren'Py: la carpeta `game/`, incluyendo lo que hay dentro de los archivos .rpa.

Los .zip y los .rpa se leen en memoria, sin extraer nada al disco.
"""

from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from . import rgss, rpa

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".bmp", ".svg"}
AUDIO_EXT = {".ogg", ".mp3", ".wav", ".opus", ".flac", ".m4a", ".mid", ".midi", ".wma"}
VIDEO_EXT = {".webm", ".mp4", ".ogv", ".mkv", ".avi", ".mpg"}
FONT_EXT = {".ttf", ".otf", ".ttc"}
# `tl/` (traducciones) no se saltea: el análisis la trata aparte.
SKIP_DIRS = {"cache", "saves", "save", "__pycache__", ".git", "node_modules"}

RM_SYSTEM = "data/System.json"
# extensión cifrada de RPG Maker → extensión real
RM_ENCRYPTED = {
    ".rpgmvp": ".png", ".png_": ".png",
    ".rpgmvo": ".ogg", ".ogg_": ".ogg",
    ".rpgmvm": ".m4a", ".m4a_": ".m4a",
}
RM_HEADER_LEN = 16


def is_rgss_data(rel: str) -> bool:
    """`Data/System.rxdata` (XP), `.rvdata` (VX), `.rvdata2` (VX Ace), en cualquier combinación de mayúsculas."""
    low = rel.lower()
    return low.startswith("data/system.") and PurePosixPath(low).suffix in rgss.DATA_EXT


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
        self._rgss: dict[str, tuple[str, rgss.Entry]] = {}  # archivos dentro de Game.rgssad
        self._encrypted: dict[str, str] = {}  # nombre real → archivo cifrado
        self._rm_key: bytes | None = None
        self.archives: list[dict] = []
        self.archive_warnings: list[dict] = []
        self._engine: str = "renpy"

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
            if RM_SYSTEM in loose_set:
                self._engine = "rpgmaker"
                self._all = self._rm_files(loose_set)
                return self._all
            rgss_archives = [f for f in loose if f.lower().endswith(rgss.ARCHIVE_EXT) and "/" not in f]
            if rgss_archives or any(is_rgss_data(f) for f in loose):
                self._engine = "rpgmaker"
                self._all = self._rgss_files(loose_set, rgss_archives)
                return self._all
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

    @property
    def engine(self) -> str:
        """"rpgmaker" o "renpy"."""
        self.files()
        return self._engine

    def _rgss_files(self, loose: set[str], archives: list[str]) -> list[str]:
        lower = {f.lower() for f in loose}
        for arc in archives:
            try:
                with self._open_loose(arc) as fh:
                    version, index = rgss.read_archive_index(fh)
            except (rgss.ArchiveError, OSError, ValueError) as exc:
                self.archive_warnings.append({"level": "error", "file": arc, "line": None,
                                              "message": f"No se pudo abrir el archivo {arc}: {exc}"})
                self.archives.append({"path": arc, "version": None, "files": 0, "ok": False})
                continue
            count = 0
            for name, entry in index.items():
                if _skip(name) or name.lower() in lower or name in self._rgss:
                    continue  # lo suelto tiene prioridad (así lo hace el juego)
                self._rgss[name] = (arc, entry)
                count += 1
            self.archives.append({"path": arc, "version": version, "files": count, "ok": True})
        return sorted(loose | set(self._rgss))

    def _rm_files(self, loose: set[str]) -> list[str]:
        out = set()
        for rel in loose:
            stem, dot, ext = rel.rpartition(".")
            real = RM_ENCRYPTED.get("." + ext.lower()) if dot else None
            if real:
                logical = stem + real
                if logical not in loose:  # si está la versión sin cifrar, se usa esa
                    self._encrypted[logical] = rel
                    out.add(logical)
                continue
            out.add(rel)
        return sorted(out)

    def _decrypt(self, data: bytes) -> bytes:
        if self._rm_key is None:
            try:
                with self._open_loose(RM_SYSTEM) as fh:
                    system = json.loads(fh.read().decode("utf-8-sig"))
                self._rm_key = bytes.fromhex(system.get("encryptionKey") or "")
            except (OSError, ValueError, AttributeError):
                self._rm_key = b""
        body = data[RM_HEADER_LEN:]
        key = self._rm_key
        if not key:
            return body
        head = bytes(b ^ key[i % len(key)] for i, b in enumerate(body[:16]))
        return head + body[16:]

    def encrypted_name(self, rel: str) -> str | None:
        """El archivo cifrado del que sale `rel`, si lo hay."""
        return self._encrypted.get(rel)

    def archived_in(self, rel: str) -> str | None:
        if rel in self._rgss:
            return self._rgss[rel][0]
        hit = self._archived.get(rel)
        return hit[0] if hit else None

    def read_bytes(self, rel: str) -> bytes:
        self.files()  # arma los índices (.rpa, archivos cifrados) si hace falta
        enc = self._encrypted.get(rel)
        if enc:
            with self._open_loose(enc) as fh:
                return self._decrypt(fh.read())
        packed = self._rgss.get(rel)
        if packed:
            with self._open_loose(packed[0]) as fh:
                return rgss.read_archive_member(fh, packed[1])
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
        self.files()  # arma los índices (.rpa, archivos cifrados) si hace falta
        enc = self._encrypted.get(rel)
        if enc:
            return max(0, self._loose_size(enc) - RM_HEADER_LEN)
        if rel in self._rgss:
            return self._rgss[rel][1].size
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
        if game_dir != root:
            self.name = root.name
        elif root.name in ("game", "www"):
            self.name = root.parent.name
        else:
            self.name = root.name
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
        if base and base.name in ("game", "www") and base.parent.name:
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
    """Busca la carpeta del juego dentro del zip (puede estar anidada).

    RPG Maker: la que tiene `data/System.json`. Ren'Py: la carpeta `game/`.
    """
    rm = [n[: -len(RM_SYSTEM)] for n in names if n == RM_SYSTEM or n.endswith("/" + RM_SYSTEM)]
    for n in names:  # XP / VX / VX Ace: Game.rgssad o Data/System.rxdata
        low = n.lower()
        base = low.rsplit("/", 1)[-1]
        if base.endswith(rgss.ARCHIVE_EXT):
            rm.append(n[: len(n) - len(base)])
        elif (low == "data/" + base or low.endswith("/data/" + base)) and is_rgss_data("data/" + base):
            rm.append(n[: len(n) - len("data/" + base)])
    if rm:
        return min(rm, key=len)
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
        if p.name == "System.json" and p.parent.name == "data":
            return open_game(p.parent.parent, display_name)
        if p.suffix.lower() in (".exe", ".html", ".rpgproject", ".rmmzproject", ".ini", ".rxproj", ".rvproj",
                                ".rvproj2") or p.suffix.lower() in rgss.ARCHIVE_EXT:
            return open_game(p.parent, display_name)
        if p.suffix in (".rpy", ".rpyc", ".rpa"):
            return DirSource(p.parent, p.parent)
        raise ValueError("El archivo no es un .zip ni un juego de RPG Maker")
    if p.name == "data" and (p / "System.json").is_file():
        p = p.parent
    if (p / RM_SYSTEM).is_file():
        return DirSource(p, p)
    if (p / "www" / RM_SYSTEM).is_file():
        return DirSource(p, p / "www")
    if p.name.lower() == "data" and any(is_rgss_data("data/" + f.name) for f in p.iterdir()):
        p = p.parent
    if any(f.suffix.lower() in rgss.ARCHIVE_EXT for f in p.iterdir() if f.is_file()) or (
            (p / "Data").is_dir() and any(is_rgss_data("data/" + f.name) for f in (p / "Data").iterdir())):
        return DirSource(p, p)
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
