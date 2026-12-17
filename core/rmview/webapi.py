"""Versión para el navegador: el mismo análisis, corriendo en Python dentro de la página (Pyodide).

No hay servidor: el navegador le pasa los archivos del juego (objetos `File` de una carpeta o un .zip) y esto responde
las mismas rutas `/api/...` que el servidor local, desde la memoria. Nada se sube a ningún lado.
"""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import uuid
from pathlib import PurePosixPath

from . import cfdata
from .analyze import analyze_source
from .gmwin import GmError
from .loader import GameSource, ZipSource, _skip, _zip_game_prefix
from .rmmap import MapViews
from .server_common import MEDIA_TYPES, meta_of
from .translate.service import ServiceError
from .translate.web import WebTranslation


class JsFile(io.RawIOBase):
    """Un `File` del navegador como archivo binario de Python. Lee de a trozos con `FileReaderSync` (solo en workers)."""

    def __init__(self, js_file, reader):
        self._f = js_file
        self._r = reader
        self._pos = 0
        self._size = int(js_file.size)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self._pos = offset
        elif whence == 1:
            self._pos += offset
        else:
            self._pos = self._size + offset
        self._pos = max(0, self._pos)
        return self._pos

    def read(self, n: int = -1) -> bytes:
        if self._pos >= self._size:
            return b""
        end = self._size if n is None or n < 0 else min(self._size, self._pos + n)
        buf = self._r.readAsArrayBuffer(self._f.slice(self._pos, end))
        self._pos = end
        return buf.to_py().tobytes() if hasattr(buf, "to_py") else bytes(buf)

    def readall(self) -> bytes:
        return self.read(-1)

    def readinto(self, b) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class WebSource(GameSource):
    """Los archivos de una carpeta elegida en el navegador (`rels` = rutas relativas, `files` = los `File`)."""

    in_folder = True

    def __init__(self, rels: list[str], files: list, reader, display_name: str | None = None):
        super().__init__()
        self._reader = reader
        self.prefix = _zip_game_prefix(rels)
        base = PurePosixPath(self.prefix.rstrip("/")) if self.prefix else None
        self.origin = display_name or (rels[0].split("/")[0] if rels else "juego")
        if base and base.name in ("game", "www") and base.parent.name:
            self.name = base.parent.name
        elif base:
            self.name = base.name
        else:
            self.name = self.origin
        self._map: dict[str, object] = {}
        for rel, f in zip(rels, files):
            if rel.startswith(self.prefix):
                short = rel[len(self.prefix):]
                if short and not _skip(short):
                    self._map[short] = f

    def _loose_files(self) -> list[str]:
        return sorted(self._map)

    def _open_loose(self, rel: str):
        return JsFile(self._map[rel], self._reader)

    def _loose_size(self, rel: str) -> int:
        return int(self._map[rel].size)


class WebZipSource(ZipSource):
    """Un .zip elegido en el navegador (se lee a pedido, sin cargarlo entero)."""

    def __init__(self, js_file, reader):
        # ZipSource.__init__ abre `path`: acá se le pasa un archivo ya abierto
        super().__init__(JsFile(js_file, reader), display_name=str(js_file.name))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------------------------

_games: dict[str, tuple[GameSource, set[str]]] = {}
_irs: dict[str, dict] = {}
_map_views: dict[str, MapViews] = {}
_translation = WebTranslation(_games)
if sys.platform == "emscripten":  # solo dentro del navegador
    WebTranslation.use_browser_requests()


def _reader():
    from js import FileReaderSync  # type: ignore[import-not-found]

    return FileReaderSync.new()


def analyze(entries, zip_file=None) -> str:
    """`entries`: lista JS de `{rel, file}` (carpeta) o `zip_file`: un `File` .zip. Devuelve el meta como JSON."""
    reader = _reader()
    if zip_file is not None:
        src: GameSource = WebZipSource(zip_file, reader)
    else:
        items = [(str(e.rel), e.file) for e in entries]
        src = WebSource([r for r, _ in items], [f for _, f in items], reader)
    ir = analyze_source(src)
    ir["game"]["source_path"] = None
    aid = uuid.uuid4().hex[:12]
    # Los archivos quedan abiertos mientras dure la pestaña, para servir imágenes y audio
    allowed: set[str] = set()
    for files in ir["assets"]["files"].values():
        allowed.update(files)
    _games[aid] = (src, allowed)
    _irs[aid] = ir
    meta = meta_of(aid, ir)
    meta["preview"] = True
    return json.dumps(meta, ensure_ascii=False)


def _game(aid: str):
    if aid not in _games:
        raise KeyError("Análisis no encontrado")
    return _games[aid]


class NotFound(Exception):
    pass


def translation_step(aid: str) -> float:
    return _translation.step(aid)


def handle(method: str, path: str, query_json: str = "{}", body=None,
           filename: str = "") -> tuple[int, str, object]:
    """Responde una ruta de `/api/...`. Devuelve (estado, tipo de contenido, cuerpo en str o bytes)."""
    parts = [p for p in path.split("/") if p]
    query = json.loads(query_json or "{}")
    try:
        if parts[:2] == ["api", "translators"] or (
                parts[:2] == ["api", "analyses"] and len(parts) > 3 and parts[3].startswith("translation")):
            raw = body.to_py().tobytes() if hasattr(body, "to_py") else bytes(body or b"")
            ctype, out = _translation.handle(method, parts[1:], query, raw, filename or "")
            return 200, ctype, out
        if parts[:2] == ["api", "analyses"]:
            if len(parts) == 2:
                metas = [dict(meta_of(a, ir), preview=True) for a, ir in _irs.items()]
                metas.sort(key=lambda m: m.get("analyzed_at") or "", reverse=True)
                return 200, "application/json", json.dumps(metas, ensure_ascii=False)
            aid = parts[2]
            if aid not in _irs:
                raise NotFound("Análisis no encontrado")
            if len(parts) == 3:
                if method == "DELETE":
                    src, _ = _games.pop(aid)
                    src.close()
                    _irs.pop(aid, None)
                    _map_views.pop(aid, None)
                    _translation.service.cancel(aid)
                    _translation.steps.pop(aid, None)  # la traducción en marcha no sigue enviando textos
                    _translation.service.forget(aid)
                    return 200, "application/json", '{"ok":true}'
                return 200, "application/json", json.dumps(_irs[aid], ensure_ascii=False)
            what = parts[3]
            src, allowed = _game(aid)
            if what == "asset":
                rel = query.get("path", "")
                if rel not in allowed and not src.allows(rel):
                    raise NotFound("Archivo no encontrado")
                try:
                    data = src.read_bytes(rel)
                except (OSError, KeyError) as exc:
                    raise NotFound(f"No se pudo leer: {exc}")
                return 200, MEDIA_TYPES.get(os.path.splitext(rel)[1].lower(), "application/octet-stream"), data
            if what == "rmmap":
                if src.engine != "rpgmaker":
                    raise NotFound("No es un juego de RPG Maker")
                mv = _map_views.get(aid) or _map_views.setdefault(aid, MapViews(src))
                view = mv.view(int(parts[4]))
                if view is None:
                    raise NotFound("Mapa no encontrado")
                allowed.update(mv.files(view))
                return 200, "application/json", json.dumps(view, ensure_ascii=False)
            gm = src.gm if src.engine == "gamemaker" else None
            if what == "cfevents":
                cf = src.cf if src.engine == "clickteam" else None
                if cf is None:
                    raise NotFound("No es un juego de Clickteam Fusion")
                try:
                    view = cfdata.frame_events(cf, int(query.get("index", "0")))
                except (struct.error, IndexError, ValueError, KeyError) as exc:
                    return 500, "application/json", json.dumps({"detail": f"No se pudieron leer los eventos: {exc}"})
                if view is None:
                    raise NotFound("Frame no encontrado")
                return 200, "application/json", json.dumps(view, ensure_ascii=False)
            if what == "cfframe":
                cf = src.cf if src.engine == "clickteam" else None
                if cf is None:
                    raise NotFound("No es un juego de Clickteam Fusion")
                try:
                    view = cf.frame_view(int(query.get("index", "0")))
                except (struct.error, IndexError, ValueError, KeyError) as exc:
                    return 500, "application/json", json.dumps({"detail": f"No se pudo leer el frame: {exc}"})
                if view is None:
                    raise NotFound("Frame no encontrado")
                return 200, "application/json", json.dumps(view, ensure_ascii=False)
            if what in ("gmcode", "gmroom"):
                if gm is None:
                    raise NotFound("No es un juego de GameMaker")
                name = query.get("name")
                try:
                    if what == "gmroom":
                        out = gm.room(name or "")
                    elif name is None:
                        out = {"entries": gm.code_list(), "error": getattr(gm, "code_error", None)}
                    else:
                        out = gm.code_text(name)
                except (GmError, struct.error, IndexError, ValueError, RecursionError) as exc:
                    return 500, "application/json", json.dumps({"detail": f"No se pudo leer {name}: {exc}"})
                if out is None:
                    raise NotFound("No encontrado")
                return 200, "application/json", json.dumps(out, ensure_ascii=False)
        raise NotFound("Ruta no encontrada")
    except ServiceError as exc:
        return exc.status, "application/json", json.dumps({"detail": str(exc)}, ensure_ascii=False)
    except NotFound as exc:
        return 404, "application/json", json.dumps({"detail": str(exc)}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return 500, "application/json", json.dumps({"detail": f"Error interno: {exc}"}, ensure_ascii=False)
