"""Rutas `/api/analyses/{id}/translation…` del servidor local."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from ..loader import open_game
from .llm import Claude, OpenAICompatible
from .providers import PROVIDERS
from .service import Service, ServiceError

PROVIDERS.update({p.id: p for p in (Claude, OpenAICompatible)})


class Translation(BaseModel):
    target: str


class Key(BaseModel):
    key: str
    url: str | None = None  # API compatible con OpenAI: la clave solo se manda a la dirección con la que se guardó


class Glossary(BaseModel):
    terms: dict[str, str]


class FontChoice(BaseModel):
    id: str | None = None  # "" = la del juego, "dejavu" o "system:archivo.ttf"
    scale: float | None = None  # cuánto agrandarla (1 = como está)


class AutoRequest(BaseModel):
    provider: str
    source: str = "auto"
    lang: str = "es"
    names: bool = False  # los nombres propios no se traducen salvo que se pida
    model: str | None = None
    url: str | None = None


def register(app: FastAPI, data_dir: Callable[[], Path], check_id: Callable[[str], Path]) -> Service:
    def game_path(aid: str) -> str:
        ir = check_id(aid)
        meta = json.loads((ir.parent / f"{aid}.meta.json").read_text(encoding="utf-8"))
        path = meta.get("source_path")
        if not path:
            raise ServiceError(400, "Para traducir, abrí el juego por la ruta de su carpeta")
        return path

    @contextmanager
    def source(aid: str):
        path = game_path(aid)
        try:
            src = open_game(path)
        except FileNotFoundError:
            raise ServiceError(404, f"El juego ya no está en {path}")
        try:
            yield src
        finally:
            src.close()

    service = Service(lambda: data_dir().parent, source, game_path, PROVIDERS, lambda aid, job: job.thread.start())

    @app.exception_handler(ServiceError)
    def service_error(request: Request, exc: ServiceError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    def download(data: bytes, mime: str, name: str) -> Response:
        return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    base = "/api/analyses/{aid}/translation"

    @app.get(base)
    def get_translation(aid: str, lang: str = "es"):
        return service.get(aid, lang)

    @app.get(base + "/glossary")
    def get_glossary(aid: str, lang: str = "es"):
        return service.get_glossary(aid, lang)

    @app.put(base + "/glossary")
    def put_glossary(aid: str, body: Glossary, lang: str = "es"):
        return service.put_glossary(aid, body.terms, lang)

    @app.get(base + "/font")
    def get_font(aid: str, lang: str = "es"):
        return service.get_font(aid, lang)

    @app.get(base + "/font/file")
    def font_file(aid: str, lang: str = "es"):
        return Response(service.preview_font(aid, lang), media_type="font/ttf")

    @app.put(base + "/font")
    def choose_font(aid: str, body: FontChoice, lang: str = "es"):
        if body.scale is not None:
            return service.set_font_scale(aid, body.scale, lang)
        return service.choose_font(aid, body.id or "", lang)

    @app.post(base + "/font")
    def upload_font(aid: str, file: UploadFile = File(...), lang: str = "es"):
        return service.upload_font(aid, file.file.read(30_000_001), file.filename or "", lang)

    @app.put(base + "/{uid}")
    def put_translation(aid: str, uid: str, body: Translation, lang: str = "es"):
        return service.put(aid, uid, body.target, lang)

    @app.get(base + ".csv")
    def export_csv(aid: str, lang: str = "es"):
        return download(service.export_csv(aid, lang), "text/csv; charset=utf-8", f"traduccion-{aid}.csv")

    @app.get(base + ".zip")
    def export_patch(aid: str, lang: str = "es"):
        return download(service.patch(aid, lang), "application/zip", f"traduccion-{lang}.zip")

    @app.post(base + "/import")
    def import_csv(aid: str, file: UploadFile = File(...), lang: str = "es"):
        return service.import_csv(aid, file.file.read(), lang)

    @app.get("/api/translators")
    def translators():
        return service.translators()

    @app.put("/api/translators/{provider}/key")
    def put_key(provider: str, body: Key):
        return service.put_key(provider, body.key, body.url)

    @app.delete("/api/translators/{provider}/key")
    def remove_key(provider: str):
        return service.delete_key(provider)

    @app.post(base + "/auto")
    def start_auto(aid: str, body: AutoRequest):
        return service.start(aid, body.provider, body.source, body.lang, body.names, body.model, body.url)

    @app.get(base + "/auto")
    def auto_state(aid: str):
        return service.state(aid)

    @app.delete(base + "/auto")
    def cancel_auto(aid: str):
        return service.cancel(aid)

    return service
