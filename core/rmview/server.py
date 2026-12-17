"""API local (FastAPI) y servidor del visor web."""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import cfdata
from .analyze import analyze_path
from .loader import open_game
from .rmmap import MapViews
from .gmwin import GmError
from .translate.api import register as register_translation

WEB_DIST = Path(__file__).parent / "web_dist"
ID_RE = re.compile(r"^[a-f0-9]{12}$")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
LOCAL_ORIGINS = {"127.0.0.1", "localhost", "::1"}


def data_dir() -> Path:
    base = os.environ.get("RMVIEW_DATA") or (
        Path(os.environ["LOCALAPPDATA"]) / "rmview" if os.environ.get("LOCALAPPDATA") else Path.home() / ".rmview"
    )
    d = Path(base) / "analyses"
    d.mkdir(parents=True, exist_ok=True)
    return d


class PathRequest(BaseModel):
    path: str


from .server_common import MEDIA_TYPES, meta_of as _meta  # noqa: E402


class _AssetCache:
    """Juegos abiertos para servir imágenes/audio (los últimos 3)."""

    def __init__(self, size: int = 3):
        self.size = size
        self.items: dict[str, tuple] = {}
        # FastAPI atiende varios pedidos a la vez: sin esto, las primeras imágenes de un juego lo abrirían varias veces
        self.lock = threading.Lock()

    def get(self, aid: str):
        with self.lock:
            return self._get(aid)

    def _get(self, aid: str):
        if aid in self.items:
            val = self.items.pop(aid)
            self.items[aid] = val
            return val
        meta_p = data_dir() / f"{aid}.meta.json"
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HTTPException(404, "Análisis no encontrado")
        if not meta.get("source_path"):
            raise HTTPException(404, "Las vistas previas solo están disponibles para juegos abiertos por ruta")
        ir = json.loads(_check_id(aid).read_text(encoding="utf-8"))
        allowed = set()
        for files in ir["assets"]["files"].values():
            allowed.update(files)
        try:
            src = open_game(meta["source_path"])
            src.files()
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, f"El juego ya no está en {meta['source_path']}: {exc}")
        self.items[aid] = (src, allowed)
        while len(self.items) > self.size:
            # no se cierra: otro pedido puede estar leyéndolo todavía (se libera al dejar de usarse)
            self.items.pop(next(iter(self.items)))
        return self.items[aid]

    def drop(self, aid: str) -> None:
        with self.lock:
            self.items.pop(aid, None)


def _save(ir: dict) -> dict:
    aid = uuid.uuid4().hex[:12]
    d = data_dir()
    (d / f"{aid}.json").write_text(json.dumps(ir, ensure_ascii=False), encoding="utf-8")
    meta = _meta(aid, ir)
    (d / f"{aid}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def _check_id(aid: str) -> Path:
    if not ID_RE.match(aid):
        raise HTTPException(404, "Análisis no encontrado")
    p = data_dir() / f"{aid}.json"
    if not p.exists():
        raise HTTPException(404, "Análisis no encontrado")
    return p


def create_app() -> FastAPI:
    app = FastAPI(title="Ren'Py Viewer", docs_url="/api/docs", openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Evita que otra página web use el servidor local (DNS rebinding).
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host and host not in ALLOWED_HOSTS:
            return PlainTextResponse("Host no permitido", status_code=403)
        # Lo que escribe tampoco se acepta desde una página de otro sitio (CSRF).
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None \
                and urlsplit(origin).hostname not in LOCAL_ORIGINS:
            return PlainTextResponse("Origen no permitido", status_code=403)
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/analyses")
    def list_analyses():
        items = []
        for p in data_dir().glob("*.meta.json"):
            try:
                items.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        items.sort(key=lambda x: x.get("analyzed_at") or "", reverse=True)
        return items

    @app.get("/api/analyses/{aid}")
    def get_analysis(aid: str):
        return FileResponse(_check_id(aid), media_type="application/json")

    assets = _AssetCache()
    translation = register_translation(app, data_dir, _check_id)

    @app.get("/api/analyses/{aid}/asset")
    def get_asset(aid: str, path: str):
        _check_id(aid)
        src, allowed = assets.get(aid)
        if path not in allowed and not src.allows(path):  # solo imágenes/audio/video/fuentes del juego analizado
            raise HTTPException(404, "Archivo no encontrado")
        try:
            data = src.read_bytes(path)
        except (OSError, KeyError) as exc:
            raise HTTPException(404, f"No se pudo leer: {exc}")
        ext = os.path.splitext(path)[1].lower()
        return Response(data, media_type=MEDIA_TYPES.get(ext, "application/octet-stream"),
                        headers={"Cache-Control": "private, max-age=3600"})

    map_views: dict[str, MapViews] = {}
    map_lock = threading.Lock()

    @app.get("/api/analyses/{aid}/rmmap/{map_id}")
    def get_rm_map(aid: str, map_id: int):
        """RPG Maker: tiles y eventos de un mapa para dibujarlo en Jugar."""
        _check_id(aid)
        src, allowed = assets.get(aid)
        with map_lock:
            mv = map_views.get(aid)
            if mv is None or mv.cv.src is not src:
                if src.engine != "rpgmaker":
                    raise HTTPException(404, "No es un juego de RPG Maker")
                mv = map_views[aid] = MapViews(src)
                while len(map_views) > 3:
                    map_views.pop(next(iter(map_views)))
        view = mv.view(map_id)
        if view is None:
            raise HTTPException(404, "Mapa no encontrado")
        allowed.update(mv.files(view))  # las imágenes del mapa se pueden pedir por /asset
        return view

    @app.get("/api/analyses/{aid}/gmcode")
    def get_gm_code(aid: str, name: str | None = None):
        """GameMaker: sin `name`, la lista de bloques de código; con `name`, el código de uno (el .gml del proyecto
        tal cual o el reconstruido del bytecode)."""
        _check_id(aid)
        src, _ = assets.get(aid)
        gm = src.gm if src.engine == "gamemaker" else None
        if gm is None:
            raise HTTPException(404, "No es un juego de GameMaker")
        try:
            if name is None:
                return {"entries": gm.code_list(), "error": getattr(gm, "code_error", None)}
            out = gm.code_text(name)
        except (GmError, struct.error, IndexError, ValueError, RecursionError) as exc:
            raise HTTPException(500, f"No se pudo leer el código {name}: {exc}")
        if out is None:
            raise HTTPException(404, "Código no encontrado")
        return out

    @app.get("/api/analyses/{aid}/gmroom")
    def get_gm_room(aid: str, name: str):
        """GameMaker: capas, tiles e instancias de una room para dibujarla en Mundo."""
        _check_id(aid)
        src, _ = assets.get(aid)
        gm = src.gm if src.engine == "gamemaker" else None
        if gm is None:
            raise HTTPException(404, "No es un juego de GameMaker")
        try:
            view = gm.room(name)
        except (GmError, struct.error, IndexError, ValueError) as exc:
            raise HTTPException(500, f"No se pudo leer la room {name}: {exc}")
        if view is None:
            raise HTTPException(404, "Room no encontrada")
        return view

    @app.get("/api/analyses/{aid}/cfevents")
    def get_cf_events(aid: str, index: int):
        """Clickteam Fusion: la tabla de eventos de un frame (condiciones a la izquierda, acciones por objeto)."""
        _check_id(aid)
        src, _ = assets.get(aid)
        cf = src.cf if src.engine == "clickteam" else None
        if cf is None:
            raise HTTPException(404, "No es un juego de Clickteam Fusion")
        try:
            view = cfdata.frame_events(cf, index)
        except (struct.error, IndexError, ValueError, KeyError) as exc:
            raise HTTPException(500, f"No se pudieron leer los eventos del frame {index}: {exc}")
        if view is None:
            raise HTTPException(404, "Frame no encontrado")
        return view

    @app.get("/api/analyses/{aid}/cfframe")
    def get_cf_frame(aid: str, index: int):
        """Clickteam Fusion: los objetos colocados en un frame, con posición, tamaño e imagen, para dibujarlo en Mundo."""
        _check_id(aid)
        src, _ = assets.get(aid)
        cf = src.cf if src.engine == "clickteam" else None
        if cf is None:
            raise HTTPException(404, "No es un juego de Clickteam Fusion")
        try:
            view = cf.frame_view(index)
        except (struct.error, IndexError, ValueError, KeyError) as exc:
            raise HTTPException(500, f"No se pudo leer el frame {index}: {exc}")
        if view is None:
            raise HTTPException(404, "Frame no encontrado")
        return view

    @app.delete("/api/analyses/{aid}")
    def delete_analysis(aid: str):
        p = _check_id(aid)
        assets.drop(aid)
        with map_lock:
            map_views.pop(aid, None)
        translation.cancel(aid)  # una traducción automática en marcha seguiría enviando textos
        translation.forget(aid)
        p.unlink(missing_ok=True)
        (p.parent / f"{aid}.meta.json").unlink(missing_ok=True)
        return {"ok": True}

    @app.post("/api/analyze/path")
    def analyze_from_path(req: PathRequest):
        path = req.path.strip().strip('"')
        if not path:
            raise HTTPException(400, "Falta la ruta")
        try:
            ir = analyze_path(path)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return _save(ir)

    @app.post("/api/analyze/upload")
    def analyze_upload(file: UploadFile = File(...)):
        name = file.filename or "juego.zip"
        if not name.lower().endswith(".zip"):
            raise HTTPException(400, "Subí un archivo .zip con el juego")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
        try:
            with tmp:
                shutil.copyfileobj(file.file, tmp, 1024 * 1024)
            try:
                ir = analyze_path(tmp.name, display_name=name)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            return _save(ir)
        finally:
            os.unlink(tmp.name)


    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        return JSONResponse({"detail": f"Error interno: {exc}"}, status_code=500)

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    else:
        @app.get("/")
        def no_web():
            return PlainTextResponse(
                "El visor web no está compilado. Ejecutá `npm run build` dentro de la carpeta web/.")

    return app
